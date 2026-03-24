import os
import time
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
GROUP_ID = "extraction-phase1"
RUN_NAME = "pdf-to-md-extraction"

GEMINI_MODEL_NAME = settings.gemini.gemini_model_name
GEMINI_API_KEY = settings.gemini.api_key

os.environ["GEMINI_API_KEY"] = GEMINI_API_KEY
os.environ["WANDB_API_KEY"] = WANDB_API_KEY

INPUT_DIR = PROJECT_ROOT / "data/raw/pdf"
OUTPUT_DIR = PROJECT_ROOT / "data/extracted_md"
SCHEMA_PATH = PROJECT_ROOT / "master_schema.json"
LOG_DIR = settings.project_root / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = LOG_DIR / "02_pdf_to_md_extractor.log"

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
        RotatingFileHandler(LOG_FILE, maxBytes=5_000_000, backupCount=3, encoding="utf-8"),
        logging.StreamHandler()
    ]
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


def atomic_save_markdown(content: str, original_filename: str) -> Path:
    """Saves raw text (Markdown) atomically."""
    output_path = OUTPUT_DIR / f"{Path(original_filename).stem}.md"
    temp_path = output_path.with_suffix(".tmp")

    try:
        with temp_path.open("w", encoding="utf-8") as f:
            f.write(content)

        shutil.move(str(temp_path), str(output_path))
        return output_path

    except Exception as e:
        if temp_path.exists():
            temp_path.unlink()
        raise IOError(f"Failed to save file {output_path}: {e}")


@retry_with_backoff(max_retries=3)
def process_single_pdf(file_path: Path) -> Tuple[str, Dict[str, Any]]:
    """Uploads and extracts data with robust error handling and cleanup."""

    response = None
    uploaded_file = None

    try:
        new_filename = file_path.stem + ".md"
            
        logger.info(f"Uploading {file_path.name}...")
        uploaded_file = client.files.upload(file=file_path)

        prompt = f"""
        You are an advanced Document Digitization Engine. 

        TASK:
        Convert the attached PDF document into a clean, structured Markdown text file. 

        REQUIREMENTS:
        1. **Text Content:** Transcribe all text verbatim. Preserve the original hierarchy using Markdown headers (# for Title, ## for Sections, etc.).
        2. **Tables:** You MUST transcribe all tables into valid Markdown table format. 
        - Ensure every row and column is preserved. 
        - Do not flatten tables into lists; keep the grid structure.
        - If a table spans multiple pages, merge it into a single table.
        3. **Images & Charts:** - If an image contains text (e.g., a scanned document or chart labels), transcribe that text.
        - If an image is a photo or diagram, insert a brief description in brackets, e.g., `[Image: Layout of the ICU Ward]`.
        4. **Layout:** Remove headers, footers, and page numbers that repeat on every page.

        OUTPUT FORMAT:
        Return ONLY the Markdown text. Do not include conversational filler like "Here is the text."
        """

        response = client.models.generate_content(
            model=GEMINI_MODEL_NAME, contents=[prompt, uploaded_file]
        )

        usage = {
            "input_tokens": response.usage_metadata.prompt_token_count,
            "output_tokens": response.usage_metadata.candidates_token_count,
            "thoughts_tokens": response.usage_metadata.thoughts_token_count,
            "total_tokens": response.usage_metadata.total_token_count,
        }

        return response.text, usage

    except Exception as e:
        logger.error(f"Error processing {file_path.name}: {e}")
        raise  # Trigger retry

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
            "Output Length (Chars)",
            "Error",
        ]
    )

    try:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

        all_files = sorted(list(INPUT_DIR.glob("*.pdf")))
        total_files = len(all_files)

        if total_files == 0:
            logger.warning("No markdown files found to process.")

        logger.info(f"Found {total_files} markdown files. Starting Extraction...")

        for index, file_path in enumerate(all_files):

            try:

                expected_md_path = OUTPUT_DIR / f"{file_path.stem}.md"
                file_name = file_path.name

                if expected_md_path.exists():

                    logger.info(
                        f"[{index+1}/{total_files}] Skipping {file_path.name} (Exists)"
                    )

                    wandb.log({"skipped": 1, "processed": 0})

                    continue

                logger.info(f"[{index+1}/{total_files}] Processing {file_path.name}...")
                start_time = time.time()

                markdown_text, usage = process_single_pdf(file_path)

                char_count = len(markdown_text)

                # Save
                save_path = atomic_save_markdown(markdown_text, file_path.name)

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
                        "characters_count": char_count,
                    }
                )

                results_table.add_data(file_name, "Success", elapsed, char_count, None)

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

                results_table.add_data(file_name, "Failed", elapsed, 0, str(e))

                continue

        logger.info("Batch processing complete.")

    except Exception as fatal_error:
        logger.critical(f"Fatal script error: {fatal_error}")
        exit(1)

    finally:
        wandb.log({"extraction_results": results_table})
        wandb.finish()
        logger.info("W&B Run finished.")
