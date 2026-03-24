import json
import logging
import time
from src.config.settings import settings
from pathlib import Path
from typing import Dict, Any, Optional
from tqdm import tqdm 
from neo4j import GraphDatabase, Driver, exceptions
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
from logging.handlers import RotatingFileHandler

NEO4J_URI = settings.neo4j.uri
NEO4J_USER = settings.neo4j.username
NEO4J_PASSWORD = settings.neo4j.password
PROJECT_ROOT = settings.project_root

JSON_DIR = PROJECT_ROOT / "data/extracted_json"
MD_DIR = PROJECT_ROOT / "data/extracted_md"

LOG_DIR = settings.project_root / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = LOG_DIR / "04_loader.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(module)s - %(message)s",
    handlers=[
        RotatingFileHandler(LOG_FILE, maxBytes=5_000_000, backupCount=3, encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

class Neo4jLoader:
    def __init__(self, uri: str, auth: tuple):
        self.uri = uri
        self.auth = auth
        self.driver: Optional[Driver] = None

    def __enter__(self):
        self.connect()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
        
    @retry(
        retry=retry_if_exception_type(exceptions.ServiceUnavailable),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, min=2, max=10)
    )
    def connect(self):
        """Establishes connection with exponential backoff for resilience."""
        try:
            self.driver = GraphDatabase.driver(self.uri, auth=self.auth)
            self.driver.verify_connectivity()
            logger.info(f"Connected to Neo4j at {self.uri}")
        except Exception as e:
            logger.error(f"Connection failed: {e}")
            raise
        
    def close(self):
        if self.driver:
            self.driver.close()

    def setup_constraints(self):
        """
        Creates constraints to ensure data integrity and query performance.
        Production Best Practice: Always index your MERGE keys.
        """
        queries = [
            "CREATE CONSTRAINT document_filename IF NOT EXISTS FOR (d:Document) REQUIRE d.filename IS UNIQUE",
            "CREATE CONSTRAINT regional_center_id IF NOT EXISTS FOR (rc:RegionalCenter) REQUIRE rc.name IS UNIQUE",
            "CREATE CONSTRAINT hospital_site_id IF NOT EXISTS FOR (hs:HospitalSite) REQUIRE hs.name IS UNIQUE",
            "CREATE INDEX document_year IF NOT EXISTS FOR (d:Document) ON (d.year)",
            "CREATE INDEX province_name IF NOT EXISTS FOR (p:Province) ON (p.name)"
        ]
        
        try:
            with self.driver.session() as session:
                for q in queries:
                    session.run(q)
            logger.info("Constraints and Indexes verified.")
        except Exception as e:
            logger.error(f"Failed to create constraints: {e}")
            raise

    @staticmethod
    def _ingest_transaction(tx, json_data: Dict[str, Any], raw_text: str):
        """
        Maps the Master Schema to the Knowledge Graph.
        """
        
        query = """
        // ============================================
        // 1. CREATE THE DOCUMENT NODE (Source of Truth)
        // ============================================
        MERGE (d:Document {filename: $data.rag_metadata.filename})
        SET d.title = $data.rag_metadata.document_title,
            d.organization = $data.rag_metadata.source_organization,
            d.year = toInteger($data.rag_metadata.publication_year),
            d.type = $data.rag_metadata.document_type,
            d.period = $data.rag_metadata.time_period_covered,
            d.language = $data.rag_metadata.language,
            d.full_text = $raw_text,
            d.processed_at = datetime()

        // ============================================
        // 2. CREATE THE REGIONAL CENTER (The Legal Entity)
        // ============================================
        WITH d
        MERGE (rc:RegionalCenter {name: COALESCE($data.hospital_identity.hospital_name, 'Unknown Center')})
        SET rc.acronym = $data.hospital_identity.hospital_acronym,
            rc.legal_status = $data.hospital_identity.legal_status,
            
            // Aggregated Capacity
            rc.total_beds_theoretical = toInteger($data.infrastructure_and_capacity.total_theoretical_bed_capacity),
            rc.total_beds_functional = toInteger($data.infrastructure_and_capacity.total_functional_bed_capacity),
            
            // Financial Stats
            rc.total_budget = toFloat($data.financial_management.budget_allocation.total_budget_dh),
            rc.total_revenue = toFloat($data.financial_management.revenue_generation.total_own_revenue_dh),
            
            // HR Stats
            rc.total_staff = toInteger($data.human_resources.total_staff_count)

        // Link Document to Center
        MERGE (d)-[:REPORTS_ON]->(rc)

        // ============================================
        // 3. LOCATION & CATCHMENT AREA
        // ============================================
        FOREACH (prov_name IN $data.hospital_identity.catchment_area.provinces_list |
            MERGE (p:Province {name: prov_name})
            MERGE (rc)-[:SERVES_PROVINCE]->(p)
        )
        
        // Link Address City
        MERGE (c:City {name: COALESCE($data.hospital_identity.address.city, 'Unknown City')})
        MERGE (rc)-[:LOCATED_IN]->(c)

        // ============================================
        // 4. SITES AND UNITS (The Physical Hospitals)
        // ============================================
        // We use UNWIND to loop through the "sites_and_units" array
        WITH d, rc
        UNWIND $data.infrastructure_and_capacity.sites_and_units AS site
            MERGE (hs:HospitalSite {name: site.site_name})
            SET hs.type = site.site_type,
                hs.bed_capacity = toInteger(site.bed_capacity),
                hs.dialysis_generators = toInteger(site.dialysis_generators_functional_count),
                hs.consultation_rooms = toInteger(site.consultation_rooms_count)
            
            // Link Site to Regional Center
            MERGE (rc)-[:HAS_SITE]->(hs)
            
            // Link Site to Document (so we know which report mentioned this specific site)
            MERGE (hs)-[:MENTIONED_IN]->(d)

        // ============================================
        // 5. DETAILED METRICS (Attached to Document for RAG)
        // ============================================
        // Since stats change yearly, we store specific metrics on the REPORT relationship
        // or strictly on the Document node to avoid overwriting current values with old ones.
        
        // Example: Capture COVID-19 specific data if it exists
        WITH d, rc
        CALL apoc.do.when(
            $data.covid_19_data IS NOT NULL,
            'MERGE (cv:CovidStats {id: d.filename + "_covid"}) 
             SET cv.total_deaths = toInteger(covid.total_deaths),
                 cv.pcr_tests = toInteger(covid.pcr_tests_total)
             MERGE (d)-[:HAS_COVID_DATA]->(cv)',
            '',
            {d:d, covid:$data.covid_19_data}
        ) YIELD value AS _ignore

        // ============================================
        // 6. ISSUES & ANOMALIES (Crucial for Audits)
        // ============================================
        // We extract lists of issues as separate nodes for easy searching
        FOREACH (issue IN $data.infrastructure_and_capacity.infrastructure_issues |
            MERGE (i:Issue {description: issue})
            MERGE (d)-[:IDENTIFIED_ISSUE]->(i)
            MERGE (rc)-[:HAS_REPORTED_ISSUE]->(i)
        )
        """
        
        tx.run(query, data=json_data, raw_text=raw_text)

    def process_file(self, json_file: Path):
        """Orchestrates the loading of a single file."""
        
        try:
            
            # Load JSON
            with json_file.open("r", encoding="utf-8") as f:
                data = json.load(f)

            # JSON Validation
            metadata = data.get("rag_metadata", {})
            target_filename = metadata.get("filename")
            
            if not target_filename:
                logger.warning(f"   Skipping {json_file.name}: Missing 'rag_metadata.filename'")
                return

            # Check if document already exists in Neo4j
            with self.driver.session() as session:
                record = session.run(
                    "MATCH (d:Document {filename: $filename}) RETURN d.filename AS exists", 
                    filename=target_filename
                ).single()
                
                if record:
                    logger.info(f"Skipping: {target_filename} (Already in database)")
                    return
                
            # Load Markdown Content
            md_path = MD_DIR / target_filename
            if md_path.exists():
                with md_path.open("r", encoding="utf-8") as f:
                    raw_text = f.read()
            else:
                logger.warning(f"   Text missing for: {target_filename} (Path: {md_path})")
                raw_text = "Content missing or file not found."

            # Execute Transaction
            with self.driver.session() as session:
                session.execute_write(self._ingest_transaction, data, raw_text)
                
            logger.info(f"Loaded: {target_filename}")

        except json.JSONDecodeError:
            logger.error(f"Corrupt JSON file: {json_file.name}")
        except Exception as e:
            logger.error(f"Failed processing {json_file.name}: {e}")

    def run(self):
        """Main execution flow."""
        
        self.setup_constraints()

        if not JSON_DIR.exists() or not MD_DIR.exists():
            logger.critical(f"Data directories missing. Checked: \n - {JSON_DIR} \n - {MD_DIR}")
            return

        json_files = sorted(list(JSON_DIR.glob("*.json")))
        total = len(json_files)
        logger.info(f"Starting Ingestion Job for {total} json files.")

        start_time = time.time()
        
        for f in tqdm(json_files, desc="Ingesting", unit="file"):
            self.process_file(f)

        duration = time.time() - start_time
        logger.info(f"Job Complete. Processed {total} files in {duration:.2f} seconds.")

if __name__ == "__main__":
    try:
        with Neo4jLoader(NEO4J_URI, (NEO4J_USER, NEO4J_PASSWORD)) as loader:
            loader.run()
    except KeyboardInterrupt:
        logger.warning("Job interrupted by user.")
    except Exception as e:
        logger.critical(f"Fatal Error: {e}")