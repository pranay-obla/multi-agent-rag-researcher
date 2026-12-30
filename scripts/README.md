# Scripts

Run these from the project root.

| Script | When you need it |
|---|---|
| `verify_papers.py` | After editing `data/papers.csv` |
| `download_pdfs.py` | To rebuild the corpus from the PDFs |
| `record_corpus_versions.py` | After downloading new papers |
| `gcp_setup.sh` | Once, before your first deployment |

`verify_papers.py` looks up every arXiv ID and compares the title it gets back with the one in the CSV. A mistyped ID
usually points to a real but unrelated paper, and this catches it. It writes `data/papers_verified.csv`, which the
chunking step reads.

`download_pdfs.py` fetches the exact versions listed in `data/pdf_versions.csv`. It waits 3 seconds between requests,
as arXiv asks, and skips files you already have, so you can stop it and run it again. If a checksum differs, it
reports the file and continues, because arXiv sometimes regenerates the PDF of an unchanged version.

`record_corpus_versions.py` reads the version stamp arXiv prints on the first page of each PDF and writes
`data/pdf_versions.csv`.

`gcp_setup.sh` prepares a Google Cloud project. It turns on the APIs, creates an image repository and a Firestore
database, creates a service account that can only use Firestore and read the app's three secrets, and copies your API
keys from `.env` into Secret Manager. Running it again is safe, and it uploads your current keys as new versions.

`deploy.sh`, in the project root, builds the image and deploys it. Run it each time you want to publish a change.
