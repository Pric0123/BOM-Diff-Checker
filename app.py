import os
import csv
import io
import json
import requests
from flask import Flask, render_template, request, jsonify, session
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.secret_key = os.urandom(24)

MOUSER_API_KEY = "6aafa713-5a63-4310-9899-0847ac6bbdde"
MOUSER_API_URL = "https://api.mouser.com/api/v1/search/keyword"

REQUIRED_COLS = {"Reference", "Value", "Footprint", "Quantity", "Manufacturer", "MPN"}


def parse_bom_csv(file_content: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO(file_content))
    rows = []
    for row in reader:
        cleaned = {k.strip(): v.strip() for k, v in row.items() if k}
        rows.append(cleaned)
    return rows


def diff_boms(v1_rows: list[dict], v2_rows: list[dict]) -> dict:
    def key(row):
        return row.get("Reference", "").strip()

    v1_map = {key(r): r for r in v1_rows}
    v2_map = {key(r): r for r in v2_rows}

    all_refs = set(v1_map) | set(v2_map)

    added, removed, changed, unchanged = [], [], [], []

    for ref in sorted(all_refs):
        if ref not in v1_map:
            added.append({"status": "added", **v2_map[ref]})
        elif ref not in v2_map:
            removed.append({"status": "removed", **v1_map[ref]})
        else:
            r1, r2 = v1_map[ref], v2_map[ref]
            diffs = {k: {"old": r1.get(k, ""), "new": r2.get(k, "")}
                     for k in set(r1) | set(r2)
                     if r1.get(k, "") != r2.get(k, "")}
            if diffs:
                changed.append({"status": "changed", "diffs": diffs, **r2})
            else:
                unchanged.append({"status": "unchanged", **r2})

    return {
        "added": added,
        "removed": removed,
        "changed": changed,
        "unchanged": unchanged,
        "summary": {
            "added": len(added),
            "removed": len(removed),
            "changed": len(changed),
            "unchanged": len(unchanged),
            "total_v1": len(v1_rows),
            "total_v2": len(v2_rows),
        }
    }


def query_mouser(mpn: str) -> dict:
    if not mpn or mpn.strip() == "":
        return {"error": "No MPN provided"}
    try:
        payload = {
            "SearchByKeywordRequest": {
                "keyword": mpn,
                "records": 1,
                "startingRecord": 0,
                "searchOptions": "string",
                "searchWithSYMlink": "string"
            }
        }
        resp = requests.post(
            f"{MOUSER_API_URL}?apiKey={MOUSER_API_KEY}",
            json=payload,
            timeout=8
        )
        data = resp.json()
        parts = data.get("SearchResults", {}).get("Parts", [])
        if not parts:
            return {"stock": "N/A", "price": "N/A", "url": ""}
        part = parts[0]
        price_breaks = part.get("PriceBreaks", [])
        price = price_breaks[0].get("Price", "N/A") if price_breaks else "N/A"
        return {
            "stock": part.get("AvailabilityInStock", "N/A"),
            "price": price,
            "currency": price_breaks[0].get("Currency", "USD") if price_breaks else "USD",
            "url": part.get("MouserPartNumberUrl", ""),
            "manufacturer": part.get("Manufacturer", ""),
            "description": part.get("Description", ""),
        }
    except Exception as e:
        return {"error": str(e)}


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/diff", methods=["POST"])
def diff():
    f1 = request.files.get("bom_v1")
    f2 = request.files.get("bom_v2")

    if not f1 or not f2:
        return jsonify({"error": "Please upload both BOM files."}), 400

    try:
        v1_content = f1.read().decode("utf-8-sig")
        v2_content = f2.read().decode("utf-8-sig")
        v1_rows = parse_bom_csv(v1_content)
        v2_rows = parse_bom_csv(v2_content)
    except Exception as e:
        return jsonify({"error": f"CSV parse error: {e}"}), 400

    result = diff_boms(v1_rows, v2_rows)
    session["diff_result"] = json.dumps(result)
    return render_template("results.html", result=result)


@app.route("/api/stock", methods=["GET"])
def stock():
    mpn = request.args.get("mpn", "")
    data = query_mouser(mpn)
    return jsonify(data)


if __name__ == "__main__":
    app.run(debug=True, port=5000)
