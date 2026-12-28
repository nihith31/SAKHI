"""Loads the PDFs in knowledge_base/pdfs into the Supabase `documents` table.

Run from the backend folder:

    python -m app.ingest_pdfs            # (re)ingest every PDF in the folder
    python -m app.ingest_pdfs --prune    # ...and also delete stored chunks whose
                                         # source PDF is no longer in the folder

Embeddings come from the hosted Gemini API (see app/services/embeddings.py).
Stored vectors must come from the SAME model/dimensions that the app uses to
embed questions, so re-run this whenever EMBEDDING_MODEL or EMBEDDING_DIMS change.
"""
import os
import sys

# Add the parent directory (backend root) to python path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pypdf import PdfReader
from app.config import settings
from app.services.embeddings import embedding_service, EmbeddingError
from app.services.supabase_client import supabase_admin


# 1. Setup paths
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PDFS_DIR = os.path.join(BASE_DIR, "knowledge_base", "pdfs")

# Ensure the pdfs folder exists
os.makedirs(PDFS_DIR, exist_ok=True)

# 2. Chunking configuration
CHUNK_SIZE = 800
CHUNK_OVERLAP = 150
INSERT_BATCH = 50

def get_text_chunks(text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP):
    """Splits a string of text into chunks of chunk_size with overlap."""
    chunks = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        chunks.append(text[start:end])
        start += (chunk_size - overlap)
    return chunks

def main():
    prune = "--prune" in sys.argv
    print("[Ingestion] Checking for PDF documents to ingest...")

    if not embedding_service.configured:
        print("[ERROR] GEMINI_API_KEY is not set. Add it to backend/.env first.")
        return

    # Get all PDF files
    pdf_files = [f for f in os.listdir(PDFS_DIR) if f.endswith(".pdf")]

    if not pdf_files:
        print(f"[Ingestion] No PDFs found. Please drop your PCOS PDFs in: {PDFS_DIR}")
        return

    print(f"[Ingestion] Embedding model: {settings.EMBEDDING_MODEL} ({settings.EMBEDDING_DIMS} dims)")

    for pdf_file in pdf_files:
        pdf_path = os.path.join(PDFS_DIR, pdf_file)
        print(f"\n[Ingestion] Processing '{pdf_file}'...")

        try:
            reader = PdfReader(pdf_path)
            full_text = []
            for page in reader.pages:
                text = page.extract_text()
                if text:
                    full_text.append(text)

            raw_text = "\n".join(full_text)
            if not raw_text.strip():
                print(f"[WARNING] No text could be extracted from {pdf_file}. Skipping.")
                continue

            chunks = [c.strip() for c in get_text_chunks(raw_text) if c.strip()]
            print(f"[Ingestion] Split '{pdf_file}' into {len(chunks)} chunks.")

            # Generate ALL embeddings first, so a failure part-way through leaves
            # the old chunks for this file untouched.
            rows = []
            for i, chunk in enumerate(chunks, 1):
                rows.append({
                    "content": chunk,
                    "embedding": embedding_service.embed_document(chunk),
                    "source": pdf_file,
                })
                if i % 25 == 0 or i == len(chunks):
                    print(f"[Ingestion]   embedded {i}/{len(chunks)}", flush=True)

            # Replace old chunks for this file
            supabase_admin.table("documents").delete().eq("source", pdf_file).execute()
            saved = 0
            for start in range(0, len(rows), INSERT_BATCH):
                res = supabase_admin.table("documents").insert(rows[start:start + INSERT_BATCH]).execute()
                saved += len(res.data)
            print(f"[OK] Successfully ingested '{pdf_file}'! Chunks saved: {saved}")

        except EmbeddingError as e:
            print(f"[ERROR] Embedding failed for {pdf_file}: {e}. Old chunks for this file were kept.")
        except Exception as e:
            print(f"[ERROR] Failed to process {pdf_file}: {e}")

    if prune:
        stored = supabase_admin.table("documents").select("source").execute().data
        stale = sorted({r["source"] for r in stored} - set(pdf_files))
        for source in stale:
            supabase_admin.table("documents").delete().eq("source", source).execute()
            print(f"[Prune] Deleted stored chunks for '{source}' (no longer in the pdfs folder)")
        if not stale:
            print("[Prune] Nothing to prune.")

if __name__ == "__main__":
    main()
