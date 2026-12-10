from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

root = Path(__file__).resolve().parents[1]
output = root / "dist" / "lambda-track-c.zip"
output.parent.mkdir(exist_ok=True)
with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
    for filename in sorted((root / "lambda_src").iterdir()):
        if filename.suffix in {".py", ".html", ".json"}:
            archive.write(filename, arcname=filename.name)
    for filename in sorted((root / "lambda_src" / "fonts").glob("*.woff2")):
        archive.write(filename, arcname=f"fonts/{filename.name}")
print(output)
