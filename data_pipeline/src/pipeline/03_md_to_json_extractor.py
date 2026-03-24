import os
import time
import json
import logging
import functools
import shutil
import sys
import wandb
import weave
from pathlib import Path
from typing import Dict, Any, Tuple
from google import genai
from src.config.settings import settings
from logging.handlers import RotatingFileHandler

if sys.platform.startswith("win"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

PROJECT_ROOT = settings.project_root

WANDB_PROJECT = settings.wandb.project_name
WANDB_API_KEY = settings.wandb.api_key
WANDB_JOB_TYPE = "extraction"
GROUP_ID = "extraction-phase2"
RUN_NAME = "md-to-json-extraction"

GEMINI_MODEL_NAME = settings.gemini.gemini_model_name
GEMINI_API_KEY = settings.gemini.api_key

os.environ["GEMINI_API_KEY"] = GEMINI_API_KEY
os.environ["WANDB_API_KEY"] = WANDB_API_KEY

INPUT_DIR = PROJECT_ROOT / "data/extracted_md"
OUTPUT_DIR = PROJECT_ROOT / "data/extracted_json"
SCHEMA_PATH = PROJECT_ROOT / "master_schema.json"

LOG_DIR = settings.project_root / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = LOG_DIR / "03_md_to_json_extractor.log"


# Initialize Client
try:
    if not os.getenv("GEMINI_API_KEY"):
        raise ValueError("Missing GEMINI_API_KEY environment variable.")
    client = genai.Client()
except Exception as e:
    print(f"CRITICAL SETUP ERROR: {e}")
    exit(1)

# Logging Configuration
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        RotatingFileHandler(
            LOG_FILE, maxBytes=5_000_000, backupCount=3, encoding="utf-8"
        ),
        logging.StreamHandler(),
    ],
)

logger = logging.getLogger(__name__)


def retry_with_backoff(max_retries=3, initial_delay=2):
    """Decorator to retry functions on transient API errors."""

    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            retries = 0
            while retries < max_retries:
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    # Retry on Rate Limits (429) or Server Errors (5xx)
                    error_msg = str(e).lower()
                    if (
                        "429" in error_msg
                        or "500" in error_msg
                        or "service unavailable" in error_msg
                    ):
                        wait_time = initial_delay * (2**retries)
                        logger.warning(f"API Error: {e}. Retrying in {wait_time}s...")
                        time.sleep(wait_time)
                        retries += 1
                    else:
                        raise e
            raise Exception(f"Max retries ({max_retries}) exceeded for {func.__name__}")

        return wrapper

    return decorator


def load_schema() -> Dict[str, Any]:
    """Loads and validates the Master Schema."""
    if not SCHEMA_PATH.exists():
        logger.critical(
            f"Schema file {SCHEMA_PATH} missing! Run schema generation first."
        )
        exit(1)

    try:
        with SCHEMA_PATH.open("r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        logger.critical(f"Schema file is corrupted: {e}")
        exit(1)


def atomic_save_json(data: Dict[str, Any], original_filename: str) -> Path:
    """Saves JSON atomically (write tmp -> rename) to prevent corruption."""
    output_path = OUTPUT_DIR / f"{Path(original_filename).stem}.json"
    temp_path = output_path.with_suffix(".tmp")

    try:
        with temp_path.open("w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

        # Atomic rename
        shutil.move(str(temp_path), str(output_path))
        return output_path

    except Exception as e:
        if temp_path.exists():
            temp_path.unlink()
        raise IOError(f"Failed to save file {output_path}: {e}")


@retry_with_backoff(max_retries=3)
def process_single_markdown(
    file_path: Path, schema: Dict[str, Any]
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Uploads and extracts data with robust error handling and cleanup."""

    file_size_mb = file_path.stat().st_size / (1024 * 1024)

    use_file_api = file_size_mb > 0.5

    response = None
    uploaded_file = None

    try:

        system_instruction = f"""
        You are an expert Data Extraction Engine.
        TASK: Extract all hospital/medical data from the provided Markdown content.
        CONSTRAINTS:
        1. Output MUST be valid JSON matching this schema: {json.dumps(schema)}
        2. Set missing fields to null.
        """

        if not use_file_api:

            with open(file_path, "r", encoding="utf-8") as f:
                raw_text = f.read()

            prompt = f"""
            {system_instruction}
            
            SOURCE DATA START
            =========================================
            {raw_text}
            =========================================
            SOURCE DATA END
            """

            response = client.models.generate_content(
                model=GEMINI_MODEL_NAME,
                contents=[prompt],
                config={"response_mime_type": "application/json"},
            )

        else:
            logger.info(
                f"Large file detected ({file_size_mb:.2f} MB, Uploading {file_path.name}..."
            )
            uploaded_file = client.files.upload(file=file_path)

            prompt = f"""
            {system_instruction}
            
            Analyze the attached Markdown file.
            """

            response = client.models.generate_content(
                model=GEMINI_MODEL_NAME,
                contents=[prompt, uploaded_file],
                config={"response_mime_type": "application/json"},
            )

        usage = {
            "input_tokens": response.usage_metadata.prompt_token_count,
            "output_tokens": response.usage_metadata.candidates_token_count,
            "thoughts_tokens": response.usage_metadata.thoughts_token_count,
            "total_tokens": response.usage_metadata.total_token_count,
        }

        try:
            parsed_data = json.loads(response.text)
            if not isinstance(parsed_data, dict):
                raise ValueError("Model output is not a dictionary.")
            return parsed_data, usage
        except Exception as e:
            raise

    except Exception as e:
        logger.error(f"Error processing {file_path.name}: {e}")
        raise ValueError(
            f"Error loading json ({e})\n response.text : ({response.text})"
        )

    finally:
        # Delete the file uploaded
        if uploaded_file:
            try:
                client.files.delete(name=uploaded_file.name)
            except Exception as cleanup_error:
                logger.warning(
                    f"Cleanup failed for {uploaded_file.name}: {cleanup_error}"
                )


if __name__ == "__main__":

    run = wandb.init(
        project=WANDB_PROJECT,
        name=RUN_NAME,
        group=GROUP_ID,
        job_type=WANDB_JOB_TYPE,
        config={
            "model": GEMINI_MODEL_NAME,
            "schema_version": "1.0",
            "input_dir": str(INPUT_DIR),
            "max_retries": 3,
        },
    )

    results_table = wandb.Table(
        columns=[
            "File Name",
            "Status",
            "Duration (s)",
            "Error",
            "Total Tokens",
            "Completeness Score",
        ]
    )

    try:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        schema = load_schema()

        all_files = sorted(list(INPUT_DIR.glob("*.md")))
        total_files = len(all_files)

        if total_files == 0:
            logger.warning("No markdown files found to process.")

        logger.info(f"Found {total_files} markdown files. Starting Extraction...")

        for index, file_path in enumerate(all_files):

            try:

                expected_json_path = OUTPUT_DIR / f"{file_path.stem}.json"
                file_name = file_path.name

                if expected_json_path.exists():

                    logger.info(
                        f"[{index+1}/{total_files}] Skipping {file_path.name} (Exists)"
                    )

                    wandb.log({"skipped": 1, "processed": 0})

                    continue

                logger.info(f"[{index+1}/{total_files}] Processing {file_path.name}...")
                start_time = time.time()

                data, usage = process_single_markdown(file_path, schema)

                total_fields = len(data.keys())
                filled_fields = len([v for v in data.values() if v is not None])
                completeness_score = (
                    filled_fields / total_fields if total_fields > 0 else 0.0
                )

                # Enrich
                data["rag_metadata"]["filename"] = file_path.name
                data["_processed_at"] = time.strftime("%Y-%m-%d %H:%M:%S")

                # Save
                save_path = atomic_save_json(data, file_path.name)

                elapsed = time.time() - start_time
                logger.info(f"Success! Saved to {save_path.name} ({elapsed:.2f}s)")

                wandb.log(
                    {
                        "duration_seconds": elapsed,
                        "processed": 1,
                        "skipped": 0,
                        "failed": 0,
                        "input_tokens": usage["input_tokens"],
                        "output_tokens": usage["output_tokens"],
                        "thoughts_tokens": usage["thoughts_tokens"],
                        "total_tokens": usage["total_tokens"],
                        "completeness_score": completeness_score,  # 0.0 to 1.0 (1.0 = perfect data)
                        "filled_fields": filled_fields,
                    }
                )

                results_table.add_data(
                    file_name,
                    "Success",
                    elapsed,
                    None,
                    usage["total_tokens"],
                    completeness_score,
                )

                time.sleep(65)

            except KeyboardInterrupt:
                logger.warning("\nUser interrupted process. Exiting safely...")
                break

            except Exception as e:

                elapsed = time.time() - start_time
                logger.error(f"FAILED {file_name}: {e}")

                wandb.log(
                    {
                        "duration_seconds": elapsed,
                        "processed": 0,
                        "skipped": 0,
                        "failed": 1,
                    }
                )

                results_table.add_data(file_name, "Failed", elapsed, str(e), 0, 0)

                continue

        logger.info("Batch processing complete.")

    except Exception as fatal_error:
        logger.critical(f"Fatal script error: {fatal_error}")
        exit(1)

    finally:
        wandb.log({"extraction_results": results_table})
        wandb.finish()
        logger.info("W&B Run finished.")
