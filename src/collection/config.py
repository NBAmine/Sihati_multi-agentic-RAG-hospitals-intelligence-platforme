from pydantic import BaseModel, Field


class CrawlConfig(BaseModel):
    max_pages: int = Field(default=200, ge=-1)
    max_documents: int = Field(default=100, ge=-1)
    max_depth: int = Field(default=5, ge=-1)
    max_bytes: int = Field(default=100 * 1024 * 1024, ge=1)
    refresh: bool = False
    discover_only: bool = False


SEEDS = {
    "hcp": [
        "https://www.hcp.ma/downloads/Annuaires-statistiques-du-Maroc-Format-Excel_t22392.html",
        "https://www.hcp.ma/downloads/Annuaires-statistiques-regionaux_t22435.html",
    ],
    "courdescomptes": ["https://www.courdescomptes.ma/publications/"],
}
