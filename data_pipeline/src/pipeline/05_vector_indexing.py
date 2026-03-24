import os
import weave
import logging
from typing import Any
from tqdm import tqdm
from src.config.settings import settings
from neo4j import GraphDatabase, exceptions
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
)
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_ollama import OllamaEmbeddings
from logging.handlers import RotatingFileHandler


WANDB_PROJECT = settings.wandb.project_name
WANDB_API_KEY = settings.wandb.api_key
RUN_NAME = "vector_indexing"

os.environ["WANDB_API_KEY"] = WANDB_API_KEY

OLLAMA_BASE_URL = settings.ollama.base_url
OLLAMA_EMBED_MODEL = settings.ollama.embed_model

NEO4J_URI = settings.neo4j.uri
NEO4J_USER = settings.neo4j.username
NEO4J_PASSWORD = settings.neo4j.password

LOG_DIR = settings.project_root / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = LOG_DIR / "05_vector_indexing.log"

# Logging Setup
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        RotatingFileHandler(LOG_FILE, maxBytes=5_000_000, backupCount=3, encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


class VectorIndexer:

    def __init__(self, uri: str | None, auth: tuple):

        self.uri = uri
        self.auth = auth

        if not NEO4J_URI or not NEO4J_USER or not NEO4J_PASSWORD:
            raise ValueError("NEO4J credentials are missing from .env")

        logger.info(f"Connecting to Ollama ({OLLAMA_EMBED_MODEL})...")
        self.embedder = OllamaEmbeddings(
            base_url=OLLAMA_BASE_URL,
            model=OLLAMA_EMBED_MODEL,
        )

        self.embedding_dimension = self._get_model_dimension()
        logger.info(f"Detected Embedding Dimension: {self.embedding_dimension}")

        # SpliT USING 1000 chars (~ 200 words)
        self.splitter = RecursiveCharacterTextSplitter(
            chunk_size=1000,
            chunk_overlap=200,
            separators=["\n\n", "\n", ".", "!", "?", ",", " ", ""],
        )

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    @retry(
        retry=retry_if_exception_type(exceptions.ServiceUnavailable),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    def connect(self):
        """Establishes connection with exponential backoff for resilience."""
        try:
            self.driver = GraphDatabase.driver(self.uri, auth=self.auth)  # type: ignore
            self.driver.verify_connectivity()
            logger.info(f"Connected to Neo4j at {self.uri}")
        except Exception as e:
            logger.error(f"Connection failed: {e}")
            raise

    def close(self):
        if self.driver:
            self.driver.close()

    def _get_model_dimension(self) -> int:
        """
        Embeds a dummy string to detect the vector size dynamically.
        """
        try:
            dummy_vector = self.embedder.embed_query("warmup")
            return len(dummy_vector)
        except Exception as e:
            logger.critical(f"Could not connect to Ollama to detect dimension: {e}")
            raise

    def create_vector_index(self):
        """
        Creates the Vector Index in Neo4j if it doesn't exist for fast search.
        """

        query = f"""
        CREATE VECTOR INDEX `chunk_vector` IF NOT EXISTS
        FOR (c:Chunk) ON (c.embedding)
        OPTIONS {{
            indexConfig: {{
                `vector.dimensions`: {self.embedding_dimension},
                `vector.similarity_function`: 'cosine'
            }}
        }}
        """
        try:
            with self.driver.session() as session:
                session.run(query)
            logger.info(f"Vector Index 'chunk_vector' verified.")
        except Exception as e:
            logger.error(f"Failed to create index: {e}")
            raise

    def fetch_documents(self):
        """
        Retrieves all Documents from Neo4j that don't have chunks yet.
        """

        query = """
        MATCH (d:Document)-[:REPORTS_ON]->(rc:RegionalCenter)
        WHERE NOT EXISTS { (d)<-[:PART_OF]-(:Chunk) }
        RETURN d.filename AS filename, 
               d.full_text AS text, 
               d.year AS year, 
               rc.name AS region
        """
        with self.driver.session() as session:
            result = session.run(query)
            return [record.data() for record in result]

    @weave.op
    def process_document(self, doc: dict[str, Any]):
        """
        Splits, Embeds, and Stores a single document.
        """

        filename = doc["filename"]
        raw_text = doc["text"]
        year = doc.get("year", "Unknown")
        region = doc.get("region", "Unknown")

        if not raw_text:
            return

        chunks = self.splitter.split_text(raw_text)
        chunk_data = []
        texts_to_embed = []

        for i, chunk_text in enumerate(chunks):
            enriched_text = (
                f"Context: Region {region}, Year {year}\nContent: {chunk_text}"
            )
            texts_to_embed.append(enriched_text)
            chunk_data.append(
                {
                    "id": f"{filename}_chunk_{i}",
                    "text": chunk_text,
                    "index": i,
                    "source": filename,
                    "year": year,
                    "region": region,
                }
            )

        try:
            vectors = self.embedder.embed_documents(texts_to_embed)

            for i, vector in enumerate(vectors):
                chunk_data[i]["embedding"] = vector

            self._save_chunks_to_graph(filename, chunk_data)

        except Exception as e:
            logger.error(f"Failed embedding {filename}: {e}")

    def _save_chunks_to_graph(self, filename: str, chunks: list[dict[str, Any]]):
        """
        Atomic transaction to save chunks and link them.
        """

        query = """
        MATCH (d:Document {filename: $filename})
        WITH d
        UNWIND $chunks AS chunk
        MERGE (c:Chunk {id: chunk.id})
        SET c.text = chunk.text,
            c.embedding = chunk.embedding,
            c.source = chunk.source,
            c.year = chunk.year,
            c.region = chunk.region,
            c.index = chunk.index
        MERGE (c)-[:PART_OF]->(d)
        """

        with self.driver.session() as session:
            session.run(query, filename=filename, chunks=chunks)

    def run(self):

        logger.info("Starting Vector Indexing Job...")

        # Create index
        self.create_vector_index()

        # Get documents that are not embedded yet
        docs = self.fetch_documents()
        total = len(docs)

        if total == 0:
            logger.info("No new documents to index. Everything is up to date!")
            return

        logger.info(f"Found {total} documents to process.")

        # Processing
        for doc in tqdm(docs, desc="Indexing", unit="doc"):
            self.process_document(doc)

        logger.info("Indexing Complete.")


if __name__ == "__main__":

    try:
        weave.init(
            project_name=WANDB_PROJECT,
            global_attributes={"job_type": "vector_indexing", "model": OLLAMA_EMBED_MODEL},
        )
        with VectorIndexer(NEO4J_URI, (NEO4J_USER, NEO4J_PASSWORD)) as indexer:
            indexer.run()
    except KeyboardInterrupt:
        logger.warning("Job interrupted by user.")
    except Exception as e:
        logger.critical(f"Fatal Error: {e}")
