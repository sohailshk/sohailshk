#!/usr/bin/env python3
"""Refresh the auto-updated parts of README.md.

- the headline numbers and the company badges at the top
- the "open_source" line in the JSON intro
- the merged-PR counts in the contributions table
- the "Recently merged" list

Run daily by .github/workflows/update-readme.yml. Every request is made
before anything is written, so if the GitHub API fails the README is left
exactly as it was.
"""

import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

USER = "sohailshk"
README = Path(__file__).resolve().parent.parent / "README.md"
RECENT = 5

# Shown at the top, each mapped to the GitHub organizations it owns. Rows:
#   1 = companies (large badges), 2 = foundations and labs (large badges),
#   3 = projects (small badges).
# A name with a merged PR gets a badge. A name with only open PRs is listed
# in the small "In review at" line instead, so nothing is overstated.
BIG_NAMES = [
    # (label, GitHub organizations, simple-icons logo, badge color, row)
    ("NVIDIA", ["NVIDIA", "NVIDIA-NeMo", "NVlabs", "isaac-sim", "NVIDIA-Omniverse"], "nvidia", "76B900", 1),
    ("Google", ["google", "google-deepmind", "google-research", "google-ai-edge", "tensorflow", "keras-team", "jax-ml"], "google", "4285F4", 1),
    ("Microsoft", ["microsoft"], "", "0078D4", 1),
    ("Meta", ["facebookresearch", "facebook", "meta-llama", "meta", "meta-pytorch"], "meta", "0467DF", 1),
    ("Apple", ["apple", "ml-explore"], "apple", "555555", 1),
    ("Hugging Face", ["huggingface"], "huggingface", "FFD21E", 1),
    ("Toyota Research Institute", ["RobotLocomotion", "ToyotaResearchInstitute", "TRI-ML"], "toyota", "EB0A1E", 1),
    ("Intel", ["intel", "openvinotoolkit", "open-edge-platform"], "intel", "0071C5", 1),
    ("Amazon", ["aws", "awslabs", "autogluon"], "", "FF9900", 1),
    ("Alibaba", ["alibaba", "modelscope", "QwenLM"], "alibabadotcom", "FF6A00", 1),
    ("Linux Foundation", ["feast-dev", "docling-project"], "linuxfoundation", "003778", 2),
    ("Apache Software Foundation", ["apache"], "apache", "D22128", 2),
    # Newton is a Linux Foundation project co-developed by these three labs.
    ("Newton · Google DeepMind, NVIDIA, Disney Research", ["newton-physics"], "", "5E35B1", 2),
    ("Python Software Foundation", ["psf"], "python", "3776AB", 2),
    ("NATS · CNCF", ["nats-io"], "natsdotio", "27AAE1", 2),
    ("OpenCV", ["opencv"], "opencv", "5C3EE8", 3),
    ("Ultralytics", ["ultralytics"], "ultralytics", "111F68", 3),
    ("Roboflow", ["roboflow"], "roboflow", "6706CE", 3),
    ("PyTorch", ["pytorch"], "pytorch", "EE4C2C", 3),
    ("Lightning AI", ["Lightning-AI"], "lightning", "792EE5", 3),
    ("vLLM", ["vllm-project"], "", "30A2FF", 3),
    ("ONNX", ["onnx"], "onnx", "005CED", 3),
    ("XGBoost", ["dmlc"], "", "189FDD", 3),
    ("Tesseract OCR", ["tesseract-ocr"], "", "1E88E5", 3),
    ("QuantLib", ["lballabio"], "", "2E7D32", 3),
    ("Lance", ["lance-format"], "", "E2583E", 3),
    ("Foxglove MCAP", ["foxglove"], "foxglove", "6F3BE8", 3),
    ("CVXPY", ["cvxpy"], "", "8C1515", 3),
    ("Xorbits Inference", ["xorbitsai"], "", "4E5BF6", 3),
    ("NumPyro", ["pyro-ppl"], "", "F05A2C", 3),
    ("InfluxData", ["influxdata"], "influxdb", "22ADF6", 3),
    ("Nixtla", ["Nixtla"], "", "0E1E3B", 3),
    ("Rerun", ["rerun-io"], "", "2E2E2E", 3),
    ("Farama · Gymnasium", ["Farama-Foundation"], "", "0081A5", 3),
    ("ROS & Gazebo", ["gazebosim", "ros-navigation", "ros2", "ros-planning"], "ros", "22314E", 3),
    ("Pillow", ["python-pillow"], "", "3D7AB3", 3),
    ("NumPy", ["numpy"], "numpy", "013243", 3),
    ("SciPy", ["scipy"], "scipy", "8CAAE6", 3),
    ("DeepSpeed", ["deepspeedai"], "", "1F6FEB", 3),
    ("Dask", ["dask"], "dask", "FC6E6B", 3),
    ("ComfyUI", ["Comfy-Org"], "", "172DD7", 3),
]

COUNT_RE = re.compile(r"(<!-- n:([\w.-]+/[\w.-]+) -->)\d*(<!-- /n -->)")
RECENT_RE = re.compile(r"(<!-- recent-merged:start -->\n).*?(<!-- recent-merged:end -->)", re.S)
BIG_RE = re.compile(r"(<!-- big-names:start -->\n).*?(<!-- big-names:end -->)", re.S)
OPEN_SOURCE_RE = re.compile(r'("open_source": ")[^"]*(")')


def search_all(query):
    """Return every search result for query (the API caps this at 1000)."""
    items, page = [], 1
    while True:
        params = {"q": query, "per_page": 100, "page": page, "sort": "updated", "order": "desc"}
        request = urllib.request.Request(
            "https://api.github.com/search/issues?" + urllib.parse.urlencode(params),
            headers={
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": f"{USER}-profile-readme",
            },
        )
        token = os.environ.get("GITHUB_TOKEN")
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        with urllib.request.urlopen(request, timeout=30) as response:
            data = json.load(response)
        items += data["items"]
        if len(data["items"]) < 100 or len(items) >= min(data["total_count"], 1000):
            return items
        page += 1


def repo_of(item):
    return item["repository_url"].split("/repos/", 1)[1]


def search_link(state, orgs):
    query = f"is:pr is:{state} author:{USER} " + " ".join(f"org:{org}" for org in orgs)
    return "https://github.com/search?" + urllib.parse.urlencode({"q": query, "type": "pullrequests"})


def badge(label, message, color, logo, link, alt, style):
    def escape(text):
        return urllib.parse.quote(text.replace("-", "--").replace("_", "__"))

    src = f"https://img.shields.io/badge/{escape(label)}-{escape(message)}-{color}?style={style}"
    if logo:
        src += f"&logo={logo}&logoColor=white"
    return f'  <a href="{link}"><img src="{src}" alt="{html.escape(alt)}"></a>'


def at_least(n):
    """199 -> 195: the "N+" numbers only ever claim what is already true."""
    return n - n % 5


def totals(merged):
    return len(merged), len({repo_of(item).lower() for item in merged})


def big_names_block(merged, opened):
    merged_by_owner = Counter(repo_of(item).split("/")[0].lower() for item in merged)
    open_by_owner = Counter(repo_of(item).split("/")[0].lower() for item in opened)
    rows, in_review = {1: [], 2: [], 3: []}, []
    for label, orgs, logo, color, row in BIG_NAMES:
        n_merged = sum(merged_by_owner[org.lower()] for org in orgs)
        n_open = sum(open_by_owner[org.lower()] for org in orgs)
        if n_merged:
            rows[row].append(badge(
                label, f"{n_merged} merged", color, logo, search_link("merged", orgs),
                f"{label}: {n_merged} merged pull request{'s' if n_merged != 1 else ''}",
                "for-the-badge" if row < 3 else "flat-square"))
        elif n_open:
            in_review.append(f'<a href="{search_link("open", orgs)}">{html.escape(label)}</a>')

    n_prs, n_repos = totals(merged)
    parts = [f'<p align="center"><b>{at_least(n_prs)}+ merged pull requests in '
             f'{at_least(n_repos)}+ open-source projects</b></p>']
    for row in (1, 2, 3):
        if rows[row]:
            parts += ['<p align="center">', *rows[row], "</p>"]
    if in_review:
        parts.append('<p align="center"><sub>In review at ' + " · ".join(in_review) + "</sub></p>")
    return "\n".join(parts) + "\n"


def recent_lines(merged):
    newest = sorted(merged, key=lambda item: item["pull_request"].get("merged_at") or "", reverse=True)
    lines = []
    for item in newest[:RECENT]:
        title = item["title"].replace("<", "&lt;").replace(">", "&gt;")
        lines.append(f"- [{repo_of(item)}#{item['number']}]({item['html_url']}) {title}")
    return lines


def main():
    text = README.read_text()
    try:
        merged = search_all(f"is:pr is:merged author:{USER} -user:{USER}")
        opened = search_all(f"is:pr is:open author:{USER} -user:{USER}")
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as error:
        print(f"GitHub API request failed, leaving README unchanged: {error}")
        return 0

    per_repo = Counter(repo_of(item).lower() for item in merged)
    updated = COUNT_RE.sub(lambda m: f"{m.group(1)}{per_repo[m.group(2).lower()]}{m.group(3)}", text)
    lines = recent_lines(merged)
    if lines:
        block = "\n".join(lines) + "\n"
        updated = RECENT_RE.sub(lambda m: m.group(1) + block + m.group(2), updated)
    if merged or opened:
        block = big_names_block(merged, opened)
        updated = BIG_RE.sub(lambda m: m.group(1) + block + m.group(2), updated)
    if merged:
        n_prs, n_repos = totals(merged)
        line = f"{at_least(n_prs)}+ merged fixes in {at_least(n_repos)}+ upstream projects"
        updated = OPEN_SOURCE_RE.sub(lambda m: m.group(1) + line + m.group(2), updated)

    if updated == text:
        print("README already up to date")
    else:
        README.write_text(updated)
        print("README updated")
    return 0


if __name__ == "__main__":
    sys.exit(main())
