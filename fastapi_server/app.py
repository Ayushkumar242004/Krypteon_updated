# app.py — CrewAI-style pipeline with RAG (FAISS) + Gemini (via OpenAI-compatible client)
import os
import json
import re
import logging
import traceback
from typing import List, Dict, Any, Optional, Union
import time # Import time module

import re
from typing import Any, Dict

from crewai_tools import SerperDevTool
from crewai_tools import ScrapeWebsiteTool
from crewai_tools import GithubSearchTool
from crewai_tools import WebsiteSearchTool

from fastapi import FastAPI, UploadFile, File, HTTPException
from pydantic import BaseModel
import faiss
import numpy as np
from sentence_transformers import SentenceTransformer
from openai import OpenAI  # OpenAI client pointed to Gemini endpoint (user had this approach)
from dotenv import load_dotenv # Import load_dotenv

# Load environment variables from .env file
load_dotenv()


import google.generativeai as genai
app = FastAPI(title="CrewAI-RAG Solidity Analyzer (Improved)")
origins = [
    "*",
  
]
# Fetch Gemini API Key from .env
API_KEY = os.getenv("GEMINI_API_KEY")
if not API_KEY:
    raise RuntimeError("❌ GENIE_API_KEY2 not found in environment variables")

genai.configure(api_key=API_KEY)
# -----------------------
# CONFIG / logging
# -----------------------
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("crewai-rag")

VULN_INDEX_PATH = "vuln_index_updated.faiss"
VULN_META_PATH = "all_vulnerabilities_updated.json"
EMBED_MODEL_NAME = "all-MiniLM-L6-v2"
RETRIEVE_K = 6
GENIE_MODEL = os.getenv("GENIE_MODEL", "gemini-2.5-flash")  # model name exposed by user's key/project

MAX_PROMPT_CHUNKS = 5

# Prefer environment variable — fallback to env var name user used previously (if present)
API_KEY = os.getenv("GENIE_API_KEY") or os.getenv("OPENAI_API_KEY")
if not API_KEY:
    # For safety: do not hardcode keys here. The user must set the env var.
    raise RuntimeError("Set GENIE_API_KEY or OPENAI_API_KEY environment variable with your Gemini/OpenAI key.")

# === OpenAI / Gemini client (pointed at Google "openai" compatibility endpoint) ===
# Note: the base_url used earlier by the user
client = OpenAI(
    api_key=API_KEY,
    base_url=os.getenv("GENIE_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/")
)

# -----------------------
# Load resources
# -----------------------
logger.info("Loading embedding model and FAISS index...")
embedder = SentenceTransformer(EMBED_MODEL_NAME)

if not os.path.exists(VULN_INDEX_PATH) or not os.path.exists(VULN_META_PATH):
    raise FileNotFoundError("vuln_index.faiss or all_vulnerabilities.json not found. Run build_index.py first.")

index = faiss.read_index(VULN_INDEX_PATH)
with open(VULN_META_PATH, "r", encoding="utf-8") as f:
    meta = json.load(f)


    
import requests
import base64
from urllib.parse import urlparse
import os
from fastapi import HTTPException




class GithubRepoRequest(BaseModel):
    repoUrl: str


@app.post("/api-github-repo-files")
async def get_github_repo_files(req: GithubRepoRequest):
    try:
        # Parse GitHub URL
        parsed_url = urlparse(req.repoUrl)
        path_parts = parsed_url.path.strip("/").split("/")

        if len(path_parts) < 2:
            raise HTTPException(status_code=400, detail="Invalid GitHub URL")

        owner = path_parts[0]
        repo = path_parts[1]

        headers = {}
        github_token = os.getenv("GITHUB_TOKEN")
        if github_token:
            headers["Authorization"] = f"token {github_token}"

        # 1️⃣ Get repository info to find the default branch
        repo_info_url = f"https://api.github.com/repos/{owner}/{repo}"
        repo_resp = requests.get(repo_info_url, headers=headers)
        if repo_resp.status_code != 200:
            raise HTTPException(
                status_code=repo_resp.status_code,
                detail="Failed to fetch repository info",
            )

        default_branch = repo_resp.json().get("default_branch", "main")

        # 2️⃣ Fetch repository tree using the default branch
        tree_url = (
            f"https://api.github.com/repos/{owner}/{repo}/git/trees/"
            f"{default_branch}?recursive=1"
        )
        response = requests.get(tree_url, headers=headers)
        if response.status_code != 200:
            raise HTTPException(
                status_code=response.status_code,
                detail="Failed to fetch repository structure",
            )

        repo_data = response.json()
        solidity_files = []

        # Filter for .sol files
        for item in repo_data.get("tree", []):
            if item["type"] == "blob" and item["path"].endswith(".sol"):
                solidity_files.append(
                    {
                        "path": item["path"],
                        "name": item["path"].split("/")[-1],
                        "url": item["url"],
                    }
                )

        # 3️⃣ Fetch content for each Solidity file
        files_with_content = []
        for file in solidity_files[:50]:  # Limit to first 50 files
            try:
                file_response = requests.get(file["url"], headers=headers)
                if file_response.status_code == 200:
                    file_data = file_response.json()
                    if file_data.get("content"):
                        content = base64.b64decode(file_data["content"]).decode("utf-8")
                        files_with_content.append(
                            {
                                "name": file["name"],
                                "path": file["path"],
                                "content": content,
                            }
                        )
            except Exception as e:
                print(f"Error fetching file {file['path']}: {str(e)}")
                # Continue even if a single file fails

        return {"files": files_with_content}

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500, detail=f"Error processing repository: {str(e)}"
        )


# -----------------------
# Helpers
# -----------------------
def embed_texts(texts: List[str]) -> np.ndarray:
    emb = embedder.encode(texts, convert_to_numpy=True)
    if emb.dtype != np.float32:
        emb = emb.astype("float32")
    return emb

def retrieve_similar(query: str, k: int = RETRIEVE_K) -> List[Dict[str, Any]]:
    q_emb = embed_texts([query])
    D, I = index.search(q_emb, k)
    results = []
    for score, idx in zip(D[0], I[0]):
        if idx < 0 or idx >= len(meta):
            continue
        entry = meta[idx].copy()
        entry["_score"] = float(score)
        results.append(entry)
    return results

def extract_text_from_response(response: Any) -> str:
    """
    Robust extraction of the textual content from varied response shapes returned by
    different OpenAI / Gemini-compatible clients.
    """
    try:
        # 1) If response has to_dict(), inspect it
        if hasattr(response, "to_dict"):
            resp_d = response.to_dict()
        else:
            # try direct dict-like
            resp_d = json.loads(json.dumps(response, default=lambda o: getattr(o, "_dict_", str(o))))
    except Exception:
        resp_d = None

    text_candidates = []

    # Look for common shapes:
    try:
        if resp_d:
            # If choices exist
            choices = resp_d.get("choices") or resp_d.get("output") or resp_d.get("outputs")
            if isinstance(choices, list) and len(choices) > 0:
                c0 = choices[0]
                # Many variants: c0.get('message') or c0.get('content') or c0.get('text') or c0.get('output_text')
                if isinstance(c0, dict):
                    # nested message -> content
                    if "message" in c0:
                        msg = c0["message"]
                        if isinstance(msg, dict):
                            # Chat message with content field
                            content = msg.get("content")
                            if isinstance(content, str):
                                text_candidates.append(content)
                            elif isinstance(content, list):
                                # join content pieces
                                for p in content:
                                    if isinstance(p, dict):
                                        text_candidates.append(p.get("text") or p.get("content") or "")
                                    elif isinstance(p, str):
                                        text_candidates.append(p)
                        elif isinstance(msg, str):
                            text_candidates.append(msg)
                    # other fallback keys
                    if "text" in c0 and isinstance(c0["text"], str):
                        text_candidates.append(c0["text"])
                    if "output_text" in c0 and isinstance(c0["output_text"], str):
                        text_candidates.append(c0["output_text"])
                    if "content" in c0:
                        # sometimes content is list/dict/str
                        content = c0["content"]
                        if isinstance(content, str):
                            text_candidates.append(content)
                        elif isinstance(content, list):
                            for p in content:
                                if isinstance(p, dict):
                                    text_candidates.append(p.get("text") or p.get("content") or "")
                                elif isinstance(p, str):
                                    text_candidates.append(p)
                else:
                    # c0 is not dict: str maybe
                    if isinstance(c0, str):
                        text_candidates.append(c0)
            # Also try top-level 'output_text' or 'text'
            if "output_text" in resp_d and isinstance(resp_d["output_text"], str):
                text_candidates.append(resp_d["output_text"])
            if "text" in resp_d and isinstance(resp_d["text"], str):
                text_candidates.append(resp_d["text"])
    except Exception:
        logger.debug("extract_text_from_response: complex parsing failed", exc_info=True)

    # As fallback, try dot access on original response object (some OpenAI objects)
    try:
        if not text_candidates:
            choices = getattr(response, "choices", None)
            if choices and len(choices) > 0:
                # choice.message might be an object
                choice0 = choices[0]
                msg = getattr(choice0, "message", None)
                # try message.content
                if msg is not None:
                    content = getattr(msg, "content", None)
                    if isinstance(content, str):
                        text_candidates.append(content)
                    elif isinstance(content, list):
                        for part in content:
                            if isinstance(part, dict):
                                text_candidates.append(part.get("text") or part.get("content") or "")
                            elif isinstance(part, str):
                                text_candidates.append(part)
                # fallback: choice0.text
                textattr = getattr(choice0, "text", None)
                if isinstance(textattr, str) and textattr:
                    text_candidates.append(textattr)
    except Exception:
        pass

    # final fallback: string representation
    if not text_candidates:
        try:
            s = str(response)
            text_candidates.append(s)
        except Exception:
            text_candidates.append("")

    # join and return best candidate (prefer first non-empty)
    for c in text_candidates:
        if isinstance(c, str) and c.strip():
            return c.strip()
    # else return concatenation
    return "\n".join([c for c in text_candidates if isinstance(c, str)])

# -----------------------
# Agents
# -----------------------
class ParserAgent:
    """Extract functions and important context from solidity code (simple heuristic)."""
    @staticmethod
    def extract_functions(sol_text: str) -> List[Dict[str,Any]]:
        lines = sol_text.splitlines()
        results = []
        for i, line in enumerate(lines):
            # skip commented-out 'function' occurrences inside block comments? Keep simple: look for 'function ' token
            if "function " in line and not line.strip().startswith("//"):
                start = max(0, i-3)
                end = min(len(lines), i+12)
                snippet = "\n".join(lines[start:end])
                results.append({"line": i+1, "snippet": snippet})
        if not results:
            results.append({"line": 1, "snippet": "\n".join(lines[:40])})
        return results

class RetrieverAgent:
    """Query FAISS and return ranked KB entries."""
    @staticmethod
    def get_relevant_context(snippet: str, k: int = RETRIEVE_K):
        hits = retrieve_similar(snippet, k=k)
        for h in hits:
            h["_sim"] = 1.0 / (1.0 + h["_score"])
        hits.sort(key=lambda x: x["_sim"], reverse=True)
        return hits

class AnalyzerAgent:
    """Combine parser + retriever to produce a finding candidate list."""
    @staticmethod
    def analyze_contract(sol_text: str) -> List[Dict[str,Any]]:
        functions = ParserAgent.extract_functions(sol_text)
        findings = []
        for f in functions:
            context_hits = RetrieverAgent.get_relevant_context(f["snippet"], k=RETRIEVE_K)
            findings.append({
                "function_line": f["line"],
                "snippet": f["snippet"],
                "context_hits": context_hits
            })
        return findings

class FixerAgent:
    """Use Gemini (via OpenAI client) + RAG context to produce explanation + suggested patch."""
    @staticmethod
    def generate_fix(snippet: str, context_docs: List[Dict[str,Any]]) -> Dict[str,Any]:
        # Build retrieval block (short)
        docs_texts = []
        for d in context_docs[:MAX_PROMPT_CHUNKS]:
            short = d.get("description") or d.get("explanation") or ""
            rem = d.get("remediation") or d.get("fix") or d.get("fixes") or ""
            docs_texts.append(f"[{d.get('swc_id', d.get('id',''))}] {d.get('title','')}\nSHORT: {short}\nFIX: {rem}\n")
        retrieval_block = "\n---\n".join(docs_texts)

        system_prompt = (
            "You are a Solidity security expert. Use ONLY the retrieved canonical docs below and the code snippet to:\n"
            "1) Identify the most likely vulnerability type (map to an SWC ID if possible).\n"
            "2) Produce a concise 1-2 line explanation of the bug.\n"
            "3) Provide a minimal code-level fix (a code snippet or unified-diff) with short justification.\n"
            "4) Provide a confidence level (high/medium/low) and reasons.\n\n"
            "Return JSON only with keys: swc_id, title, explanation, fix, confidence, notes.\n"
        )

        user_prompt = f"CODE SNIPPET (for context):\n{snippet}\n\nRETRIEVED KNOWLEDGE:\n{retrieval_block}\n\nProduce the answer now in JSON."

        try:
            # chat.completions.create is what the user used earlier (OpenAI client pointed at Gemini compatibility)
            response = client.chat.completions.create(
                model=GENIE_MODEL,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                temperature=0.0,
                max_tokens=600
            )
            text = extract_text_from_response(response)
            logger.debug("LLM raw text: %s", text[:1000])
        except Exception as e:
            logger.exception("LLM call failed")
            return {"error": str(e)}

        # Try to extract JSON payload from LLM
        jmatch = re.search(r"\{[\s\S]*\}", text)
        if jmatch:
            candidate = jmatch.group(0)
            try:
                parsed = json.loads(candidate)
                return parsed
            except Exception:
                # if it's invalid JSON, return raw for further processing
                return {"raw": text}
        else:
            # Not JSON shaped; return raw text
            return {"raw": text}



import re
from typing import Dict, Any

import re
from typing import Any, Dict

# Optional: also fallback to built-in web if you want
# from tools import web  




import asyncio

class SuggestionAgent:
    """
    Suggests natural language explanation + patched code snippet for Solidity vulnerabilities.
    Combines:
      - SWC templates (curated knowledge base)
      - Heuristic patching (fallback)
      - External search + scraping for enriched explanations
    Guarantees:
      - Always returns usable natural-language explanations
      - Always returns usable patched_code
    """

    # Free external tools
    search_tool = SerperDevTool(API_KEY = os.getenv("GENIE_API_KEY2"))        # Google-like search
    scrape_tool = ScrapeWebsiteTool()       # Web scraping
  

    SWC_TEMPLATES = {
        "SWC-107": {
            "title": "Reentrancy",
            "severity": "High",
            "nl": "External call before state update enables reentrancy. Use Checks-Effects-Interactions and a reentrancy guard.",
            "patch": (
                "import \"@openzeppelin/contracts/security/ReentrancyGuard.sol\";\n\n"
                "contract Safe is ReentrancyGuard {\n"
                "    mapping(address => uint256) public balances;\n\n"
                "    function withdraw(uint256 amount) external nonReentrant {\n"
                "        require(balances[msg.sender] >= amount, \"Insufficient funds\");\n"
                "        balances[msg.sender] -= amount;\n"
                "        (bool ok, ) = msg.sender.call{value: amount}(\"\");\n"
                "        require(ok, \"transfer failed\");\n"
                "    }\n"
                "}\n"
            )
        },
        "SWC-115": {
            "title": "Authorization via tx.origin",
            "severity": "High",
            "nl": "Do not use tx.origin for authorization — replace with msg.sender or onlyOwner.",
            "patch": "require(msg.sender == owner, \"not owner\");"
        },
        "SWC-106": {
            "title": "Unprotected SELFDESTRUCT",
            "severity": "High",
            "nl": "Unprotected selfdestruct lets anyone kill the contract. Restrict with onlyOwner.",
            "patch": (
                "import \"@openzeppelin/contracts/access/Ownable.sol\";\n"
                "contract Safe is Ownable {\n"
                "    function destroy(address payable to) external onlyOwner {\n"
                "        selfdestruct(to);\n"
                "    }\n"
                "}\n"
            )
        },
    }

    @staticmethod
    async def suggest_fix(snippet: str, analysis: dict) -> dict:
        swc = analysis.get("swc_id")
        title = analysis.get("title")
        explanation = analysis.get("explanation")
        fix_text = analysis.get("fix") or analysis.get("patch")
        confidence = analysis.get("confidence", "")

        nl_lines = []
        patched_code = None

        # --- Case 1: Known SWC template ---
        if swc and swc in SuggestionAgent.SWC_TEMPLATES:
            t = SuggestionAgent.SWC_TEMPLATES[swc]
            nl_lines.append(f"⚠ Vulnerability: {t['title']} ({swc})")
            nl_lines.append(f"Why: {t['nl']}")
            if confidence:
                nl_lines.append(f"Confidence: {confidence}")
            nl_lines.append("Suggested fix is provided below.")
            patched_code = (
                fix_text.strip() if fix_text and any(tok in fix_text for tok in ("function","contract","pragma","require"))
                else t["patch"]
            )

        # --- Case 2: Analysis has info but no SWC template ---
        elif title or explanation or (fix_text and isinstance(fix_text, str)):
            nl_lines.append(f"⚠ Vulnerability: {title or 'Unclassified'}")
            if explanation:
                nl_lines.append(f"Why: {explanation}")
            else:
                enriched = await SuggestionAgent.external_explanation(snippet)
                nl_lines.append(f"Why: {enriched}")
            if confidence:
                nl_lines.append(f"Confidence: {confidence}")
            nl_lines.append("Suggested fix is provided below.")
            patched_code = (
                fix_text.strip() if fix_text and any(tok in fix_text for tok in ("function","contract","pragma","require"))
                else SuggestionAgent.heuristic_patch(snippet)
            )

        # --- Case 3: Nothing → external tools + heuristic ---
        else:
            enriched = await SuggestionAgent.external_explanation(snippet)
            nl_lines.append(f"⚠ Vulnerability: Potential issue detected")
            nl_lines.append(f"Why: {enriched}")
            nl_lines.append("Suggested fix is provided below.")
            patched_code = SuggestionAgent.heuristic_patch(snippet)

        return {
            "raw": snippet.strip(),
            "patched_code": patched_code,
            "natural_language": "\n".join(nl_lines)
        }

    @staticmethod
    async def external_explanation(snippet: str) -> str:
        """Try multiple external tools to generate a concise natural language explanation."""
        query = f"Solidity vulnerability pattern: {snippet[:60]}"

        # 1️⃣ SerperDev search
        try:
            result = SuggestionAgent.search_tool.run(query)
            if result:
                return result[:300]
        except Exception:
            pass

        # 2️⃣ Website scraping (SWC reference)
        try:
            result = SuggestionAgent.scrape_tool.run(f"https://swcref.org/search?q={snippet[:50]}")
            if result:
                return result[:300]
        except Exception:
            pass

        # try:
        #     loop = asyncio.get_event_loop()
        #     model = SuggestionAgent.gemini_client.models
        #     response = await loop.run_in_executor(
        #         None,
        #         lambda: model.generate_content(
        #             model="gemini-2.5-pro",
        #             contents=f"""
        #             Explain the vulnerability in this Solidity code snippet in clear natural language.
        #             Also suggest recommended fixes.
        #             Code snippet:
        #             {snippet}
        #             """
        #         )
        #     )
        #     if hasattr(response, "text") and response.text:
        #         return response.text[:500]
        # except Exception:
        #     pass

        # 3️⃣ GitHub code search
        # try:
        #     result = SuggestionAgent.github_tool.run(query)
        #     if result:
        #         return result[:300]
        # except Exception:
        #     pass

        # # 4️⃣ Website search
        # try:
        #     result = SuggestionAgent.website_search_tool.run(query)
        #     if result:
        #         return result[:300]
        # except Exception:
        #     pass

        # 5️⃣ Fallback heuristic explanation
        return (
            "Potential vulnerability detected. Review for unsafe patterns like reentrancy, "
            "delegatecall misuse, selfdestruct, or access control issues."
        )

    @staticmethod
    def heuristic_patch(snippet: str) -> str:
        s = snippet.lower()
        if "call{value" in s or "call.value" in s:
            return (
                "// Heuristic fix: apply Checks-Effects-Interactions\n"
                "balances[msg.sender] -= amount;\n"
                "(bool ok, ) = msg.sender.call{value: amount}(\"\");\n"
                "require(ok, \"transfer failed\");\n"
            )
        if "tx.origin" in s:
            return snippet.replace("tx.origin", "msg.sender")
        if "selfdestruct" in s:
            return (
                "// Heuristic fix: restrict selfdestruct\n"
                "modifier onlyOwner() { require(msg.sender == owner, \"only owner\"); _; }\n"
                "function destroy(address payable to) external onlyOwner { selfdestruct(to); }\n"
            )
        if "delegatecall" in s:
            return (
                "// Heuristic fix: restrict delegatecall\n"
                "require(isTrusted(callee), \"untrusted callee\");\n"
                "(bool ok, ) = callee.delegatecall(data);\n"
                "require(ok, \"delegatecall failed\");\n"
            )
        if re.search(r"function\s+\w+\s*\(", snippet) and all(v not in snippet for v in ("external","public","internal","private")):
            return snippet.replace("{", " external {", 1)
        return "// No automatic patch available — please review manually.\n" + snippet


class RiskClassifierAgent:
    """Map LLM/KB guidance to a severity bucket."""
    SWC_SEVERITY = {
        "SWC-107": "High",  # Reentrancy
        "SWC-110": "High",
        "SWC-104": "High",
        "SWC-125": "High",
        "SWC-115": "High",  # tx.origin
        "SWC-106": "High",  # selfdestruct
        "SWC-112": "High",  # delegatecall
        "SWC-105": "High",  # unprotected ether withdrawal
        "SWC-113": "Medium",
        "SWC-100": "Medium",
        "SWC-108": "Medium",
        "SWC-134": "Low",
        # add more mappings if desired
    }

    @staticmethod
    def classify(confidence: str, swc_hint: str=None) -> str:
        if swc_hint:
            mapped = RiskClassifierAgent.SWC_SEVERITY.get(swc_hint)
            if mapped:
                return mapped
        if confidence:
            c = confidence.lower()
            if c.startswith("high"):
                return "High"
            if c.startswith("medium"):
                return "Medium"
        return "Low"

# -----------------------
# FastAPI
# -----------------------
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import StreamingResponse, JSONResponse
import io
import datetime
import matplotlib
matplotlib.use("Agg")  # headless backend
import matplotlib.pyplot as plt

from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Image as RLImage,
    Table,
    TableStyle,
    PageBreak,
    Preformatted,
)
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.units import inch
from reportlab.lib.utils import ImageReader

import json
from typing import Dict, Any



from fastapi.middleware.cors import CORSMiddleware


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class AnalysisResult(BaseModel):
    issues: List[Dict[str, Any]]
    summary: Dict[str, int]

@app.post("/analyze", response_model=AnalysisResult)
async def analyze_contract(file: UploadFile = File(...)):
    if not file.filename.endswith(".sol"):
        raise HTTPException(status_code=400, detail="Upload a .sol file")
    content = (await file.read()).decode("utf-8", errors="ignore")

    findings = AnalyzerAgent.analyze_contract(content)

    issues = []
    counts = {"High": 0, "Medium": 0, "Low": 0}

    for f in findings:
        context_hits = f["context_hits"]
        # provide the top KB hits as context docs for LLM
        fixer_result = FixerAgent.generate_fix(f["snippet"], context_hits)

        # If LLM returned structured result with swc_id/confidence
        swc = None
        conf = "low"
        if isinstance(fixer_result, dict):
            swc = fixer_result.get("swc_id")
            conf = fixer_result.get("confidence", conf)

        # If LLM didn't return swc but KB hits exist, use top KB hit as hint
        if not swc and context_hits and len(context_hits) > 0:
            top_hit = context_hits[0]
            swc_hint = top_hit.get("swc_id")
            if swc_hint:
                swc = swc_hint

        severity = RiskClassifierAgent.classify(conf, swc)
        counts[severity] += 1

        # NEW: create human-friendly suggestions and patched code
        suggestion = await SuggestionAgent.suggest_fix(f["snippet"], fixer_result if isinstance(fixer_result, dict) else {"raw": fixer_result})

        issue = {
            "function_line": f["function_line"],
            "snippet": f["snippet"],
            "kb_hits": [{"swc_id": h.get("swc_id"), "title": h.get("title"), "source": h.get("source")} for h in context_hits[:3]],
            "analysis": fixer_result,
            "severity": severity,
            "suggestion": suggestion
        }
        issues.append(issue)

    summary = {"High": counts["High"], "Medium": counts["Medium"], "Low": counts["Low"], "total": len(issues)}
    return {"issues": issues, "summary": summary}
# app/main.py
# app.py  (replace your existing file contents or the generate_pdf_bytes + helpers)

# ---------- helper: create matplotlib charts and return ReportLab Image flowable ----------
def fig_to_rl_image(fig, max_width_pts: float = None, max_height_pts: float = None):
    """
    Save matplotlib fig to a bytes buffer and return a reportlab Image scaled to fit
    max_width_pts or max_height_pts while preserving aspect ratio.
    max_width_pts / max_height_pts are in reportlab points (1 inch = 72 pts).
    """
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", dpi=150)
    plt.close(fig)
    buf.seek(0)

    # use ImageReader to get image's native size (pixels)
    reader = ImageReader(buf)
    iw, ih = reader.getSize()  # pixels (ratio matters)

    if max_width_pts:
        width_pts = max_width_pts
        height_pts = width_pts * (ih / iw)
    elif max_height_pts:
        height_pts = max_height_pts
        width_pts = height_pts * (iw / ih)
    else:
        # fallback: use a reasonable default width
        width_pts = 5 * inch
        height_pts = width_pts * (ih / iw)

    return RLImage(buf, width=width_pts, height=height_pts)


def create_donut_chart(counts: Dict[str, int], max_width_pts: float):
    # professional muted color palette
    severity_colors = {
        "high": "#C0392B",    # dark red
        "medium": "#E67E22",  # amber
        "low": "#3498DB",     # blue
    }
    labels = []
    sizes = []
    colors_list = []
    for k in ["high", "medium", "low"]:
        labels.append(f"{k.capitalize()} ({counts.get(k,0)})")
        sizes.append(counts.get(k, 0))
        colors_list.append(severity_colors.get(k))

    # render donut with limited width (centered). keep the donut compact so it doesn't become very wide
    # choose donut_width_in up to 4 inches but not wider than page content
    max_width_in = max_width_pts / inch
    donut_width_in = min(4.0, max_width_in)
    fig, ax = plt.subplots(figsize=(donut_width_in, donut_width_in * 0.9))
    wedges, texts, autotexts = ax.pie(
        sizes,
        startangle=140,
        autopct=lambda p: f"{int(round(p/100*sum(sizes)))}" if sum(sizes) else "",
        pctdistance=0.75,
        wedgeprops=dict(width=0.35),
        colors=colors_list,
    )
    ax.axis("equal")
    # smaller legend to avoid overflow
    ax.legend(wedges, labels, title="Severity", loc="lower center", bbox_to_anchor=(0.5, -0.15), ncol=3, fontsize=8)
    plt.setp(texts, fontsize=8)
    plt.setp(autotexts, fontsize=8)
    return fig_to_rl_image(fig, max_width_pts=donut_width_in * inch)


def create_horizontal_metrics_bars(metrics: Dict[str, float], max_width_pts: float):
    labels = list(metrics.keys())
    values = [metrics[k] for k in labels]
    # make a full-width slim bar figure
    fig_width_in = (max_width_pts / inch)
    fig, ax = plt.subplots(figsize=(fig_width_in, 1.9))
    bars = ax.barh(range(len(labels)), values, align='center', color="#2F80ED")
    ax.set_yticks(range(len(labels)))
    ax.set_yticklabels(labels, fontsize=9)
    ax.set_xlim(0, 100)
    ax.xaxis.set_tick_params(labelsize=8)
    for i, v in enumerate(values):
        v_int = int(v)  # ensures it's an integer
        ax.text(v_int + 1, i, f"{v_int}%", va='center', fontsize=8)
    ax.invert_yaxis()
    ax.set_xlabel("Percent", fontsize=9)
    fig.tight_layout(pad=0.5)
    return fig_to_rl_image(fig, max_width_pts=max_width_pts)


def create_issues_bar_chart(issue_types: Dict[str, int], max_width_pts: float):
    labels = list(issue_types.keys())
    values = list(issue_types.values())
    fig_width_in = (max_width_pts / inch)
    fig, ax = plt.subplots(figsize=(fig_width_in, 2.2))
    ax.bar(range(len(labels)), values, color="#4B5563")
    ax.set_ylabel("Count", fontsize=9)
    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels(labels, rotation=45, ha="right", fontsize=8)
    ax.tick_params(axis="y", labelsize=8)
    fig.tight_layout(pad=0.5)
    return fig_to_rl_image(fig, max_width_pts=max_width_pts)

# ---------- main PDF generation ----------
def add_page_number(canvas, doc):
    canvas.saveState()
    page_num_text = f"Page {doc.page}"
    canvas.setFont("Helvetica", 9)
    canvas.setFillColor(colors.grey)
    canvas.drawRightString(A4[0] - 0.5 * inch, 0.4 * inch, page_num_text)
    canvas.restoreState()


def generate_pdf_bytes(payload: Dict[str, Any]) -> bytes:
    """
    payload: JSON object with fields described below in sample_request
    returns: PDF bytes
    """
    # page and margins
    left_margin = 0.5 * inch
    right_margin = 0.5 * inch
    top_margin = 0.6 * inch
    bottom_margin = 0.6 * inch
    page_width, page_height = A4
    content_width = page_width - left_margin - right_margin

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=left_margin,
        rightMargin=right_margin,
        topMargin=top_margin,
        bottomMargin=bottom_margin,
    )
    styles = getSampleStyleSheet()
    # safe custom styles (avoid name collisions)
    styles.add(ParagraphStyle(name="TitleLarge", fontSize=20, leading=24, spaceAfter=8))
    styles.add(ParagraphStyle(name="H2", fontSize=12, leading=14, spaceAfter=6))
    styles.add(ParagraphStyle(name="NormalSmall", fontSize=9, leading=12))
    styles.add(ParagraphStyle(name="CustomCode", fontName="Courier", fontSize=8, leading=10))

    flowables = []

    # -- Cover / header --
    title = payload.get("title", "Security Audit Report")
    contract_name = payload.get("contractName", "contract.sol")
    analysis_meta = payload.get("meta", {})
    date_str = analysis_meta.get("analysisDate") or datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    summary_text = payload.get("executiveSummary", "Comprehensive security analysis report.")

    flowables.append(Paragraph(title, styles["TitleLarge"]))
    flowables.append(Paragraph(f"<b>Contract:</b> {contract_name}", styles["Normal"]))
    flowables.append(Paragraph(f"<b>Date:</b> {date_str}", styles["Normal"]))
    flowables.append(Spacer(1, 10))

    # KPI tiles as a table (4 columns) - reduced font sizes and padding
    kpis = payload.get("kpis", {})
    kpi_labels = [
        ("Security Score", kpis.get("securityScore", "N/A")),
        ("Total Issues", kpis.get("totalIssues", "N/A")),
        ("Gas Efficiency", f"{kpis.get('gasEfficiency', 'N/A')}%"),
        ("Analysis Time", kpis.get("analysisTime", "N/A"))
    ]
    table_data = []
    row = []
    for label, value in kpi_labels:
        # smaller numeric size for compactness
        node = Paragraph(f"<b>{label}</b><br/><font size=14>{value}</font>", styles["Normal"])
        row.append(node)
    table_data.append(row)
    col_w = content_width / 4.0
    t = Table(table_data, colWidths=[col_w] * 4)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#F7F9FB")),
        ("BOX", (0,0), (-1,-1), 0.4, colors.HexColor("#E0E6ED")),
        ("INNERGRID", (0,0), (-1,-1), 0.25, colors.HexColor("#E0E6ED")),
        ("ALIGN", (0,0), (-1,-1), "CENTER"),
        ("VALIGN", (0,0), (-1,-1), "MIDDLE"),
        ("LEFTPADDING", (0,0), (-1,-1), 6),
        ("RIGHTPADDING", (0,0), (-1,-1), 6),
        ("TOPPADDING", (0,0), (-1,-1), 6),
        ("BOTTOMPADDING", (0,0), (-1,-1), 6),
        ("FONTSIZE", (0,0), (-1,-1), 10),
    ]))
    flowables.append(t)
    flowables.append(Spacer(1, 10))

    # Executive summary
    flowables.append(Paragraph("Executive Summary", styles["H2"]))
    flowables.append(Paragraph(summary_text, styles["NormalSmall"]))
    flowables.append(Spacer(1, 12))

    # Visuals: stacked (donut centered, then metrics full width, then issues chart)
    vuln_counts = payload.get("vulnerabilityBreakdown", {"high":0,"medium":0,"low":0})
    metrics = payload.get("metrics", {"Security Coverage":0,"Gas Efficiency":0,"Code Quality":0})

    # Donut (centered)
    donut_img = create_donut_chart(vuln_counts, max_width_pts=content_width)
    donut_img.hAlign = "CENTER"
    flowables.append(donut_img)
    flowables.append(Spacer(1, 10))

    # Metrics (full width)
    metrics_img = create_horizontal_metrics_bars(metrics, max_width_pts=content_width)
    metrics_img.hAlign = "LEFT"
    flowables.append(metrics_img)
    flowables.append(Spacer(1, 12))

    # Issues by type chart (if provided)
    issue_types = payload.get("issuesByType", {})
    if issue_types:
        flowables.append(Paragraph("Issues by Type", styles["H2"]))
        issues_chart = create_issues_bar_chart(issue_types, max_width_pts=content_width)
        flowables.append(issues_chart)
        flowables.append(Spacer(1, 12))

    # Key Findings & Recommendations
    flowables.append(Paragraph("Key Findings & Recommendations", styles["H2"]))
    issues = payload.get("issues", [])
    if not issues:
        flowables.append(Paragraph("No issues found.", styles["NormalSmall"]))
    else:
        for idx, iss in enumerate(issues, start=1):
            heading = f"{idx}. {iss.get('title','Unknown')} — {iss.get('severity','Info').capitalize()}"
            flowables.append(Paragraph(heading, styles["Normal"]))
            meta = f"Line: {iss.get('line','-')} • Type: {iss.get('type','-')}"
            flowables.append(Paragraph(meta, styles["NormalSmall"]))
            flowables.append(Spacer(1,6))
            impact = iss.get("impact", "No specific impact provided.")
            flowables.append(Paragraph(f"<b>Impact</b>: {impact}", styles["NormalSmall"]))
            rec = iss.get("recommendation", "No recommendation provided.")
            flowables.append(Paragraph(f"<b>Recommendation</b>: {rec}", styles["NormalSmall"]))
            flowables.append(Spacer(1,6))
            code_snippet = iss.get("codeSnippet", "").strip()
            if code_snippet:
                flowables.append(Paragraph("<b>Code Snippet</b>:", styles["NormalSmall"]))
                flowables.append(Preformatted(code_snippet, styles["CustomCode"]))
            flowables.append(Spacer(1,12))
    flowables.append(PageBreak())

    # Appendix / metadata
    flowables.append(Paragraph("Appendix & Metadata", styles["H2"]))
    tool_used = payload.get("meta", {}).get("tools", "Krypteon Audit")
    flowables.append(Paragraph(f"Tools: {tool_used}", styles["NormalSmall"]))
    flowables.append(Paragraph(f"Raw payload: (truncated)", styles["NormalSmall"]))
    pretty = json.dumps(payload.get("meta", {}), indent=2)[:2000]
    flowables.append(Preformatted(pretty, styles["CustomCode"]))

    # build document with page numbers
    doc.build(flowables, onFirstPage=add_page_number, onLaterPages=add_page_number)

    buffer.seek(0)
    return buffer.read()


# ---------- FastAPI endpoint ----------
@app.post("/generate-report")
async def generate_report(request: Request):
    """
    Expects: JSON body with structure (see sample in earlier message).
    Returns: PDF as attachment (download).
    """
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Expected JSON object")

    pdf_bytes = generate_pdf_bytes(payload)
    ts = datetime.datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    contract = payload.get("contractName", "contract").replace(" ", "_")
    filename = f"{contract}_audit_{ts}.pdf"

    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename={filename}"
        },
    )

@app.get("/health")
def health():
    return {"ok": True}

class CodeRequest(BaseModel):
    codeSnippet: str

@app.post("/api/fix-code")
async def fix_code(req: CodeRequest):
    try:
        prompt = f"""
You are a strict, precise smart-contract security auditor and code fixer.
Input is a vulnerable Solidity code SNIPPET. Your job is to return a fixed version of **only that same snippet**, with the **minimal** changes needed to remove vulnerabilities while preserving behavior.

REQUIREMENTS (must follow exactly):
1. OUTPUT ONLY the patched code text. Do NOT add any explanation, comments, headings, code fences (```), or extra text of any kind.
2. Do NOT add imports, file-level wrappers, function wrappers, pragma lines, or extra braces that were not present in the original snippet.
3. Make the absolute minimal edits necessary to remove vulnerabilities (fix logic, sanitize inputs, use safe calls, add checks). Preserve original variable and function names and the snippet's structure whenever possible.
4. Do NOT invent or hallucinate missing context. If the snippet cannot be safely fixed without adding external context, return the original snippet verbatim (no extra text).
5. Do NOT add or remove leading/trailing blank lines except when strictly required by the minimal fix.
6. If multiple valid fixes exist, choose the one that changes the least text (fewest characters) while removing the vulnerability.
7. If you must add small helper checks or short one-line guards, keep them inside the snippet exactly where they belong and do not add any surrounding boilerplate.
8. NEVER include explanatory comments, TODOs, or placeholders like "<...>" in the output.

VULNERABLE SNIPPET START
{req.codeSnippet}
VULNERABLE SNIPPET END
        """

        # Initialize the Gemini model
        model = genai.GenerativeModel("gemini-2.5-flash")
        response = model.generate_content(prompt)

        fixed_code = response.text.strip()

        return JSONResponse(content={"fixedCode": fixed_code})

    except Exception as e:
        return JSONResponse(content={"error": str(e)}, status_code=500)
    
DEFAULT_JSON_TEMPLATE = {
    "title": "N/A",
    "contractName": "N/A",
    "executiveSummary": "N/A",
    "meta": {
        "analysisDate": "N/A",
        "analysisDurationSeconds": 0,
        "tools": [],
        "auditor": "N/A",
        "network": "N/A",
        "compiler": "N/A",
        "optimizer": "N/A"
    },
    "kpis": {
        "securityScore": 0,
        "totalIssues": 0,
        "gasEfficiency": 0,
        "analysisTime": 0
    },
    "vulnerabilityBreakdown": {
        "high": 0,
        "medium": 0,
        "low": 0
    },
    "metrics": {
        "Security Coverage": 0,
        "Gas Efficiency": 0,
        "Code Quality": 0,
        "Documentation": 0
    },
    "issuesByType": {},
    "issues": []
}

class AuditSession(BaseModel):
    result: dict
    contractName: str
    analysisTime: str

def merge_defaults(template: dict, data: dict) -> dict:
    """
    Recursively merge default template with actual data.
    Missing keys are filled from template.
    """
    for key, value in template.items():
        if key not in data:
            data[key] = value
        elif isinstance(value, dict) and isinstance(data[key], dict):
            merge_defaults(value, data[key])
    return data

@app.post("/api/format-audit-json")
async def format_audit_json(data: AuditSession):
    try:
        # Build strict prompt for Gemini
        prompt = f"""
You are a precise JSON formatter and smart contract auditor assistant.
Input: raw audit analysis data (from session storage).

Task:
Convert the input data into the following **exact JSON structure** with all fields:
- title
- contractName
- executiveSummary
- meta (analysisDate, analysisDurationSeconds, tools, auditor, network, compiler, optimizer)
- kpis (securityScore, totalIssues, gasEfficiency, analysisTime)
- vulnerabilityBreakdown (high, medium, low)
- metrics (Security Coverage, Gas Efficiency, Code Quality, Documentation)
- issuesByType
- issues (with title, severity, type, line, impact, recommendation, codeSnippet)

Important rules:
1. Output only JSON. Do NOT add explanations, comments, markdown, or extra text.
2. Map all input data to this structure as completely as possible.
3. Fill missing fields with reasonable defaults (numbers=0, strings="N/A") if needed.
4. Do not hallucinate extra vulnerabilities or fake data.

RAW SESSION DATA START:
{data.model_dump_json()}
RAW SESSION DATA END
"""

        # Initialize Gemini model
        model = genai.GenerativeModel("gemini-2.5-flash")
        response = model.generate_content(prompt)
        formatted_json = response.text.strip()

        # Clean Markdown code blocks if present
        if formatted_json.startswith("```"):
            formatted_json = formatted_json.strip("`")
            if formatted_json.lower().startswith("json"):
                formatted_json = formatted_json[4:].strip()

        # Parse JSON safely
        try:
            formatted_data = json.loads(formatted_json)
        except json.JSONDecodeError:
            print("Invalid JSON from Gemini model:", formatted_json)
            return JSONResponse(
                content={
                    "error": "Invalid JSON from Gemini model",
                    "raw_response": formatted_json,
                    "default_data": DEFAULT_JSON_TEMPLATE
                },
                status_code=500
            )

        # Merge defaults for any missing fields
        merged_data = merge_defaults(DEFAULT_JSON_TEMPLATE, formatted_data)

        return JSONResponse(content=merged_data)

    except Exception as e:
        print("Unexpected error:", str(e))
        return JSONResponse(content={"error": str(e)}, status_code=500)
    

class CodeRequest(BaseModel):
    codeSnippet: str

@app.post("/api/explain-issue")
async def explain_issue(req: CodeRequest):
    try:
        prompt = f"""
You are an expert smart-contract security auditor and educator. Your task is to explain the security issue in the provided code snippet and provide detailed recommendations for optimization.

Please provide:
1. A clear explanation of what the vulnerability is in 2-3 sentences
2. Why it's problematic in 1 sentence
3. Specific recommendations for fixing it in 2 sentence
4. Best practices to prevent similar issues in 2 sentence
Don't suggest anything beyond 6-7 points.
Be technical but accessible. Focus on practical advice that a developer can implement.

VULNERABLE CODE SNIPPET:
{req.codeSnippet}

Please structure your response in a clear, organized manner.
        """

        # Initialize the Gemini model
        model = genai.GenerativeModel("gemini-2.5-flash")
        response = model.generate_content(prompt)

        explanation = response.text.strip()

        return JSONResponse(content={"explanation": explanation})

    except Exception as e:
        return JSONResponse(content={"error": str(e)}, status_code=500)

# learnings
from typing import List, Dict, Any, Optional

genai.configure(api_key=os.getenv("GEMINI_API_KEY"))
YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY")

class KbHit(BaseModel):
    swc_id: Optional[str] = None
    title: str
    source: Optional[str] = None

class Suggestion(BaseModel):
    raw: Optional[str] = None
    patched_code: Optional[str] = None
    natural_language: Optional[str] = None

class Issue(BaseModel):
    function_line: Optional[int] = None
    snippet: str
    kb_hits: List[KbHit]
    analysis: Any
    severity: str
    suggestion: Optional[Union[str, Suggestion]] = None

class AnalysisSummary(BaseModel):
    High: int
    Medium: int
    Low: int
    total: int

class AnalysisResult(BaseModel):
    issues: List[Issue]
    summary: AnalysisSummary

class LinkItem(BaseModel):
    title: str
    url: str
    description: str
    channel: Optional[str] = None
    duration: Optional[str] = None
    views: Optional[str] = None

class YouTubeResponse(BaseModel):
    youtube_links: List[LinkItem]

class ArticleResponse(BaseModel):
    article_links: List[LinkItem]

# Curated video database for instant results
CURATED_VIDEOS = {
    "reentrancy": [
        LinkItem(
            title="Reentrancy Attack Explained - Smart Contract Security",
            url="https://www.youtube.com/watch?v=4Mm3BCyHtDY",
            description="Complete explanation of reentrancy attacks with code examples",
            channel="Smart Contract Programmer",
            duration="12:34",
            views="150K views"
        ),
        LinkItem(
            title="Prevent Reentrancy Attacks in Solidity",
            url="https://www.youtube.com/watch?v=6--EYK8f9YY", 
            description="How to use reentrancy guards and checks-effects-interactions pattern",
            channel="Dapp University",
            duration="15:20",
            views="89K views"
        )
    ],
    "overflow": [
        LinkItem(
            title="Integer Overflow & Underflow in Solidity",
            url="https://www.youtube.com/watch?v=_oN7XuyhoZA",
            description="Understanding Reentrancy Attacks",
            channel="Secureum",
            duration="33:09",
            views="2.5K views"
        )
    ],
    "access control": [
        LinkItem(
            title="Access Control Patterns in Smart Contracts",
            url="https://www.youtube.com/watch?v=5BYg79J4fC0",  # Replace with actual ID
            description="Implementing proper access control and ownership patterns",
            channel="Johnny Time",
            duration="18:31",
            views="3.9K views"
        )
    ],
    "general": [
        LinkItem(
            title="Smart Contract Security - Complete Guide",
            url="https://www.youtube.com/watch?v=jDbQ7roq6Qg",  
            description="Comprehensive smart contract security tutorial",
            channel="David Wong",
            duration="31:07",
            views="8.8K views"
        ),
        LinkItem(
            title="Denial of Service Attack",
            url="https://www.youtube.com/watch?v=qgc5iXOz5Lw",  # Replace with actual ID
            description="Most common Solidity vulnerabilities and how to fix them",
            channel="Ether Authority",
            duration="25:45",
            views="95K views"
        )
    ]
}

def extract_suggestion_text(suggestion: Optional[Union[str, Dict]]) -> str:
    """Extract text from suggestion whether it's string or object"""
    if not suggestion:
        return ""
    
    if isinstance(suggestion, str):
        return suggestion
    
    if isinstance(suggestion, dict):
        if suggestion.get("natural_language"):
            return suggestion["natural_language"]
        elif suggestion.get("raw"):
            return suggestion["raw"]
        elif suggestion.get("patched_code"):
            return suggestion["patched_code"]
    
    return ""

def quick_vulnerability_analysis(analysis_data: AnalysisResult) -> List[str]:
    """Fast analysis to determine main vulnerability types"""
    vulnerability_types = set()
    
    for issue in analysis_data.issues:
        # Quick keyword matching for common vulnerabilities
        snippet_lower = issue.snippet.lower()
        kb_titles = [hit.title.lower() for hit in issue.kb_hits]
        
        # Check for reentrancy patterns
        if any(keyword in snippet_lower for keyword in ['call{value:', 'call.value', 'send(', 'transfer(']):
            if any(keyword in ' '.join(kb_titles) for keyword in ['reentrancy', 're-entrancy']):
                vulnerability_types.add("reentrancy")
        
        # Check for overflow patterns
        if any(keyword in snippet_lower for keyword in ['+=', '-=', '*=', '/=']):
            if any(keyword in ' '.join(kb_titles) for keyword in ['overflow', 'underflow', 'integer']):
                vulnerability_types.add("overflow")
        
        # Check for access control patterns
        if any(keyword in snippet_lower for keyword in ['require(', 'assert(', 'onlyowner']):
            if any(keyword in ' '.join(kb_titles) for keyword in ['access control', 'authorization', 'permission']):
                vulnerability_types.add("access control")
        
        # Add based on KB hit titles
        for hit in issue.kb_hits:
            title_lower = hit.title.lower()
            if 'reentrancy' in title_lower:
                vulnerability_types.add("reentrancy")
            elif 'overflow' in title_lower or 'integer' in title_lower:
                vulnerability_types.add("overflow")
            elif 'access' in title_lower or 'control' in title_lower:
                vulnerability_types.add("access control")
            elif 'timestamp' in title_lower:
                vulnerability_types.add("timestamp")
    
    return list(vulnerability_types)

@app.post("/get-youtube-links-from-analysis", response_model=YouTubeResponse)
async def get_youtube_links_from_analysis(analysis_data: AnalysisResult):
    """
    Fast YouTube links endpoint - uses curated videos first, falls back to API if needed
    """
    try:
        # Step 1: Quick vulnerability analysis (instant)
        vulnerability_types = quick_vulnerability_analysis(analysis_data)
        print(f"Detected vulnerabilities: {vulnerability_types}")
        
        # Step 2: Get curated videos for detected vulnerabilities (instant)
        curated_links = []
        for vuln_type in vulnerability_types[:3]:  # Limit to 3 main types
            if vuln_type in CURATED_VIDEOS:
                curated_links.extend(CURATED_VIDEOS[vuln_type])
        
        # Step 3: Add general security videos if we need more
        if len(curated_links) < 3:
            curated_links.extend(CURATED_VIDEOS["general"])
        
        # Step 4: Remove duplicates and limit to 5
        unique_links = []
        seen_urls = set()
        for link in curated_links:
            if link.url not in seen_urls and len(unique_links) < 5:
                seen_urls.add(link.url)
                unique_links.append(link)
        
        # If we have at least 3 videos, return immediately
        if len(unique_links) >= 3:
            return YouTubeResponse(youtube_links=unique_links[:5])
        
        # Step 5: Only use YouTube API if we really need more videos (async)
        # This runs in background and doesn't block the response
        if len(unique_links) < 3 and YOUTUBE_API_KEY:
            # Return immediate results and fetch more in background
            background_tasks = BackgroundTasks()
            background_tasks.add_task(fetch_additional_youtube_videos, analysis_data)
        
        return YouTubeResponse(youtube_links=unique_links[:5])
        
    except Exception as e:
        print(f"Error in YouTube analysis: {e}")
        # Return curated general videos as fallback
        return YouTubeResponse(youtube_links=CURATED_VIDEOS["general"][:5])

async def fetch_additional_youtube_videos(analysis_data: AnalysisResult):
    """Background task to fetch additional videos (non-blocking)"""
    try:
        # This runs in background and doesn't affect response time
        vulnerability_types = quick_vulnerability_analysis(analysis_data)
        
        for vuln_type in vulnerability_types[:2]:
            query = f"Solidity {vuln_type} vulnerability tutorial"
            links = search_youtube_videos(query, max_results=2)
            # You could store these for future requests or cache them
            print(f"Background fetched {len(links)} videos for {vuln_type}")
            
    except Exception as e:
        print(f"Background YouTube fetch error: {e}")

def search_youtube_videos(query: str, max_results: int = 5) -> List[LinkItem]:
    """Search YouTube for videos (with timeout)"""
    if not YOUTUBE_API_KEY:
        return []
    
    try:
        search_url = "https://www.googleapis.com/youtube/v3/search"
        params = {
            'part': 'snippet',
            'q': query,
            'type': 'video',
            'maxResults': max_results,
            'key': YOUTUBE_API_KEY,
            'relevanceLanguage': 'en',
            'videoDuration': 'medium',
            'order': 'relevance'
        }
        
        # Add timeout to prevent hanging
        response = requests.get(search_url, params=params, timeout=5)
        response.raise_for_status()
        data = response.json()
        
        links = []
        for item in data.get('items', []):
            video_id = item['id']['videoId']
            snippet = item['snippet']
            
            links.append(LinkItem(
                title=snippet['title'],
                url=f"https://www.youtube.com/watch?v={video_id}",
                description=snippet['description'][:150] + "..." if len(snippet['description']) > 150 else snippet['description'],
                channel=snippet['channelTitle']
            ))
        
        return links
        
    except requests.exceptions.Timeout:
        print("YouTube API timeout")
        return []
    except Exception as e:
        print(f"YouTube API error: {e}")
        return []
    


class KbHit(BaseModel):
    swc_id: Optional[str] = None
    title: str
    source: Optional[str] = None

class Suggestion(BaseModel):
    raw: Optional[str] = None
    patched_code: Optional[str] = None
    natural_language: Optional[str] = None

class Issue(BaseModel):
    function_line: Optional[int] = None
    snippet: str
    kb_hits: List[KbHit]
    analysis: Any
    severity: str
    suggestion: Optional[Union[str, Suggestion]] = None

class AnalysisSummary(BaseModel):
    High: int
    Medium: int
    Low: int
    total: int

class AnalysisResult(BaseModel):
    issues: List[Issue]
    summary: AnalysisSummary

class LinkItem(BaseModel):
    title: str
    url: str
    description: str
    channel: Optional[str] = None

class YouTubeResponse(BaseModel):
    youtube_links: List[LinkItem]

class ArticleResponse(BaseModel):
    article_links: List[LinkItem]

# Curated articles database
CURATED_ARTICLES = {
    "reentrancy": [
        LinkItem(
            title="Reentrancy Attacks in Smart Contracts - ConsenSys",
            url="https://consensys.io/diligence/blog/2019/09/stop-using-soliditys-transfer-now/",
            description="Why you should stop using transfer() and how to prevent reentrancy attacks",
            channel="ConsenSys Diligence"
        ),
        LinkItem(
            title="Smart Contract Security: Reentrancy - OpenZeppelin",
            url="https://docs.openzeppelin.com/learn/developing-smart-contracts#reentrancy",
            description="Official OpenZeppelin guide to preventing reentrancy vulnerabilities",
            channel="OpenZeppelin"
        ),
        LinkItem(
            title="The DAO Hack: Understanding Reentrancy",
            url="https://www.gemini.com/cryptopedia/the-dao-hack-makerdao-reentrancy-attack",
            description="Historical analysis of the famous DAO hack and reentrancy vulnerability",
            channel="Gemini Cryptopedia"
        )
    ],
    "overflow": [
        LinkItem(
            title="Integer Overflow and Underflow - Solidity Docs",
            url="https://docs.soliditylang.org/en/latest/security-considerations.html#integer-overflow-and-underflow",
            description="Official Solidity documentation on integer overflow prevention",
            channel="Solidity Docs"
        ),
        LinkItem(
            title="SafeMath Library - OpenZeppelin",
            url="https://docs.openzeppelin.com/contracts/4.x/api/utils#SafeMath",
            description="OpenZeppelin's SafeMath library for safe arithmetic operations",
            channel="OpenZeppelin"
        )
    ],
    "access control": [
        LinkItem(
            title="Access Control - OpenZeppelin",
            url="https://docs.openzeppelin.com/contracts/4.x/access-control",
            description="Complete guide to implementing access control in smart contracts",
            channel="OpenZeppelin"
        ),
        LinkItem(
            title="Ownable vs AccessControl - Medium",
            url="https://medium.com/coinmonks/solidity-ownable-vs-accesscontrol-81c17c0a0c5c",
            description="Comparison of different access control patterns in Solidity",
            channel="Medium"
        )
    ],
    "general": [
        LinkItem(
            title="Smart Contract Security Best Practices",
            url="https://consensys.io/diligence/blog/2019/09/best-practices-for-smart-contract-development/",
            description="Comprehensive security best practices from ConsenSys Diligence",
            channel="ConsenSys Diligence"
        ),
        LinkItem(
            title="Solidity Security Patterns - Ethereum.org",
            url="https://ethereum.org/en/developers/docs/smart-contracts/security/",
            description="Official Ethereum security patterns and recommendations",
            channel="Ethereum.org"
        ),
        LinkItem(
            title="SWC Registry - Smart Contract Weakness Classification",
            url="https://swcregistry.io/",
            description="Complete list of smart contract vulnerabilities and examples",
            channel="SWC Registry"
        ),
        LinkItem(
            title="Smart Contract Auditing Checklist",
            url="https://github.com/trailofbits/not-so-smart-contracts",
            description="Collection of common vulnerabilities and how to find them",
            channel="Trail of Bits"
        )
    ]
}

# Enhanced curated database
CURATED_ARTICLE_DATABASE = [
    # Reentrancy Articles
    LinkItem(
        title="Preventing Reentrancy Attacks in Smart Contracts",
        url="https://medium.com/coinmonks/protect-your-solidity-smart-contracts-from-reentrancy-attacks-9972c3af7c21",
        description="Practical guide to preventing reentrancy attacks with code examples",
        channel="Medium"
    ),
    LinkItem(
        title="The Checks-Effects-Interactions Pattern",
        url="https://fravoll.github.io/solidity-patterns/checks_effects_interactions.html",
        description="Detailed explanation of the checks-effects-interactions security pattern",
        channel="Solidity Patterns"
    ),
    
    # Overflow Articles
    LinkItem(
        title="Safe Arithmetic Operations in Solidity",
        url="https://docs.openzeppelin.com/contracts/4.x/utilities#math",
        description="OpenZeppelin's math utilities for safe arithmetic operations",
        channel="OpenZeppelin"
    ),
    
    # Access Control Articles
    LinkItem(
        title="Implementing Role-Based Access Control",
        url="https://docs.openzeppelin.com/contracts/4.x/access-control",
        description="Complete guide to role-based access control in smart contracts",
        channel="OpenZeppelin"
    ),
    
    # General Security
    LinkItem(
        title="Smart Contract Security Guidelines",
        url="https://github.com/ethereum/wiki/wiki/Smart-Contract-Security-Guidelines",
        description="Official Ethereum smart contract security guidelines",
        channel="Ethereum GitHub"
    ),
    LinkItem(
        title="Common Smart Contract Vulnerabilities",
        url="https://blog.trailofbits.com/2018/04/06/how-to-prepare-for-a-smart-contract-audit/",
        description="Trail of Bits guide to common vulnerabilities and audit preparation",
        channel="Trail of Bits"
    ),
    LinkItem(
        title="Solidity Security Tips and Tricks",
        url="https://blog.sigmaprime.io/solidity-security.html",
        description="Comprehensive collection of Solidity security tips",
        channel="Sigma Prime"
    )
]

def extract_suggestion_text(suggestion: Optional[Union[str, Dict]]) -> str:
    """Extract text from suggestion whether it's string or object"""
    if not suggestion:
        return ""
    
    if isinstance(suggestion, str):
        return suggestion
    
    if isinstance(suggestion, dict):
        if suggestion.get("natural_language"):
            return suggestion["natural_language"]
        elif suggestion.get("raw"):
            return suggestion["raw"]
        elif suggestion.get("patched_code"):
            return suggestion["patched_code"]
    
    return ""

def quick_vulnerability_analysis(analysis_data: AnalysisResult) -> List[str]:
    """Fast analysis to determine main vulnerability types"""
    vulnerability_types = set()
    
    for issue in analysis_data.issues:
        # Quick keyword matching for common vulnerabilities
        snippet_lower = issue.snippet.lower()
        kb_titles = [hit.title.lower() for hit in issue.kb_hits]
        
        # Check for reentrancy patterns
        if any(keyword in snippet_lower for keyword in ['call{value:', 'call.value', 'send(', 'transfer(']):
            if any(keyword in ' '.join(kb_titles) for keyword in ['reentrancy', 're-entrancy']):
                vulnerability_types.add("reentrancy")
        
        # Check for overflow patterns
        if any(keyword in snippet_lower for keyword in ['+=', '-=', '*=', '/=']):
            if any(keyword in ' '.join(kb_titles) for keyword in ['overflow', 'underflow', 'integer']):
                vulnerability_types.add("overflow")
        
        # Check for access control patterns
        if any(keyword in snippet_lower for keyword in ['require(', 'assert(', 'onlyowner']):
            if any(keyword in ' '.join(kb_titles) for keyword in ['access control', 'authorization', 'permission']):
                vulnerability_types.add("access control")
        
        # Add based on KB hit titles
        for hit in issue.kb_hits:
            title_lower = hit.title.lower()
            if 'reentrancy' in title_lower:
                vulnerability_types.add("reentrancy")
            elif 'overflow' in title_lower or 'integer' in title_lower:
                vulnerability_types.add("overflow")
            elif 'access' in title_lower or 'control' in title_lower:
                vulnerability_types.add("access control")
            elif 'timestamp' in title_lower:
                vulnerability_types.add("timestamp")
    
    return list(vulnerability_types)

async def search_articles_google_api(query: str, max_results: int = 3) -> List[LinkItem]:
    """Search for actual articles using Google Custom Search API"""
    try:
        GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
        GOOGLE_CSE_ID = os.getenv("GOOGLE_CSE_ID")
        
        if not GOOGLE_API_KEY or not GOOGLE_CSE_ID:
            print("Google API credentials not configured")
            return []
        
        search_url = "https://www.googleapis.com/customsearch/v1"
        params = {
            'key': GOOGLE_API_KEY,
            'cx': GOOGLE_CSE_ID,
            'q': f"{query} solidity security",
            'num': max_results,
            'siteSearch': 'consensys.io,openzeppelin.com,ethereum.org,medium.com,github.com,swcregistry.io,trailofbits.com',
            'siteSearchFilter': 'i'
        }
        
        async with aiohttp.ClientSession() as session:
            async with session.get(search_url, params=params, timeout=10) as response:
                if response.status == 200:
                    data = await response.json()
                    articles = []
                    
                    for item in data.get('items', [])[:max_results]:
                        url = item.get('link', '')
                        title = item.get('title', '')
                        snippet = item.get('snippet', '')
                        
                        # Filter out unwanted pages
                        if any(domain in url for domain in ['search', 'google', 'bing']):
                            continue
                            
                        # Extract channel from URL
                        channel = url.split('/')[2] if '/' in url else "Unknown"
                        
                        articles.append(LinkItem(
                            title=title,
                            url=url,
                            description=snippet[:200] + "..." if len(snippet) > 200 else snippet,
                            channel=channel
                        ))
                    
                    print(f"Google API found {len(articles)} articles for: {query}")
                    return articles
                else:
                    error_text = await response.text()
                    print(f"Google API error: {response.status} - {error_text}")
                    return []
                
    except aiohttp.ClientError as e:
        print(f"Google API request error: {e}")
    except Exception as e:
        print(f"Google API error: {e}")
    
    return []

async def search_articles_enhanced(query: str, max_results: int = 5) -> List[LinkItem]:
    """Enhanced search with better filtering and multiple fallbacks"""
    try:
        # Try Google API first
        google_articles = await search_articles_google_api(query, max_results)
        if google_articles:
            return google_articles
        
        # Fallback to simulated search
        return await simulate_web_search(query, max_results)
                
    except Exception as e:
        print(f"Enhanced search error: {e}")
        return await simulate_web_search(query, max_results)

async def simulate_web_search(query: str, max_results: int = 3) -> List[LinkItem]:
    """Simulate web search with predefined high-quality articles"""
    # Map queries to relevant curated articles
    query_map = {
        'reentrancy': [
            LinkItem(
                title="Reentrancy Attacks in Smart Contracts - Complete Prevention Guide",
                url="https://consensys.io/diligence/blog/2019/09/stop-using-soliditys-transfer-now/",
                description="Why transfer() is dangerous and how to properly prevent reentrancy attacks",
                channel="ConsenSys Diligence"
            ),
            LinkItem(
                title="Understanding Reentrancy: The DAO Hack Analysis",
                url="https://www.gemini.com/cryptopedia/the-dao-hack-makerdao-reentrancy-attack",
                description="Detailed analysis of the famous DAO hack and reentrancy vulnerability",
                channel="Gemini Cryptopedia"
            )
        ],
        'overflow': [
            LinkItem(
                title="Integer Overflow and Underflow Protection in Solidity",
                url="https://docs.openzeppelin.com/contracts/4.x/utilities#math",
                description="Using OpenZeppelin's SafeMath and built-in checked arithmetic",
                channel="OpenZeppelin Docs"
            )
        ],
        'access control': [
            LinkItem(
                title="Smart Contract Access Control Patterns",
                url="https://docs.openzeppelin.com/contracts/4.x/access-control",
                description="Complete guide to implementing access control in Solidity",
                channel="OpenZeppelin Docs"
            )
        ],
        'default': [
            LinkItem(
                title="Smart Contract Security Best Practices",
                url="https://consensys.io/diligence/blog/2019/09/best-practices-for-smart-contract-development/",
                description="Comprehensive security guidelines for Solidity development",
                channel="ConsenSys Diligence"
            ),
            LinkItem(
                title="Solidity Security Considerations",
                url="https://ethereum.org/en/developers/docs/smart-contracts/security/",
                description="Official Ethereum security patterns and recommendations",
                channel="Ethereum.org"
            ),
            LinkItem(
                title="Common Smart Contract Vulnerabilities",
                url="https://swcregistry.io/",
                description="Smart Contract Weakness Classification Registry",
                channel="SWC Registry"
            )
        ]
    }
    
    # Find the best matching articles for the query
    query_lower = query.lower()
    articles = []
    
    # Check for specific vulnerability types
    for vuln_type in ['reentrancy', 'overflow', 'access control', 'timestamp', 'delegatecall']:
        if vuln_type in query_lower:
            articles.extend(query_map.get(vuln_type, []))
    
    # Add default articles if needed
    if len(articles) < max_results:
        articles.extend(query_map['default'])
    
    return articles[:max_results]

def get_articles_for_vulnerability(vuln_type: str) -> List[LinkItem]:
    """Get curated articles for a specific vulnerability type"""
    articles = CURATED_ARTICLES.get(vuln_type, [])
    general_articles = CURATED_ARTICLES.get("general", [])
    
    # Return specific articles first, then supplement with general ones
    result = articles.copy()
    
    # Add general articles if we need more
    for article in general_articles:
        if len(result) < 5 and article not in result:
            result.append(article)
    
    return result[:5]

def get_related_keywords(vuln_type: str) -> List[str]:
    """Get related keywords for a vulnerability type"""
    keyword_map = {
        "reentrancy": ["reentrancy", "re-entrancy", "call.value", "external call", "checks effects interactions"],
        "overflow": ["overflow", "underflow", "arithmetic", "safemath", "integer"],
        "access control": ["access control", "permission", "authorization", "onlyowner", "modifier"]
    }
    return keyword_map.get(vuln_type, [])

@app.post("/get-article-links-from-analysis", response_model=ArticleResponse)
async def get_article_links_from_analysis(analysis_data: AnalysisResult):
    """
    Get actual article links (not search links) based on analysis results
    """
    try:
        # Quick vulnerability analysis
        vulnerability_types = quick_vulnerability_analysis(analysis_data)
        print(f"Getting articles for vulnerabilities: {vulnerability_types}")
        
        # Get curated articles for detected vulnerabilities
        all_articles = []
        for vuln_type in vulnerability_types[:3]:  # Limit to 3 main types
            articles = get_articles_for_vulnerability(vuln_type)
            all_articles.extend(articles)
        
        # If we don't have enough curated articles, use Google API search
        if len(all_articles) < 3:
            for vuln_type in vulnerability_types[:2]:
                query = f"Solidity {vuln_type} vulnerability prevention"
                google_articles = await search_articles_enhanced(query, max_results=2)
                all_articles.extend(google_articles)
        
        # Add general articles if still needed
        if len(all_articles) < 3:
            general_articles = CURATED_ARTICLES.get("general", [])
            for article in general_articles:
                if len(all_articles) < 5 and article not in all_articles:
                    all_articles.append(article)
        
        # Remove duplicates and limit to 5
        unique_articles = []
        seen_urls = set()
        for article in all_articles:
            if article.url not in seen_urls and len(unique_articles) < 5:
                seen_urls.add(article.url)
                unique_articles.append(article)
        
        return ArticleResponse(article_links=unique_articles[:5])
        
    except Exception as e:
        print(f"Error in article analysis: {e}")
        # Return curated general articles as fallback
        return ArticleResponse(article_links=CURATED_ARTICLES["general"][:5])

@app.post("/get-article-links-enhanced", response_model=ArticleResponse)
async def get_article_links_enhanced(analysis_data: AnalysisResult):
    """
    Enhanced article links with curated database and smart matching
    """
    try:
        vulnerability_types = quick_vulnerability_analysis(analysis_data)
        
        # Score articles based on relevance to detected vulnerabilities
        scored_articles = []
        for article in CURATED_ARTICLE_DATABASE:
            score = 0
            article_text = f"{article.title} {article.description}".lower()
            
            for vuln_type in vulnerability_types:
                if vuln_type in article_text:
                    score += 3
                # Check for related keywords
                elif any(keyword in article_text for keyword in get_related_keywords(vuln_type)):
                    score += 1
            
            if score > 0:
                scored_articles.append((score, article))
        
        # Sort by relevance score
        scored_articles.sort(key=lambda x: x[0], reverse=True)
        
        # Get top articles
        top_articles = [article for score, article in scored_articles[:5]]
        
        # If not enough relevant articles, add general ones
        if len(top_articles) < 3:
            general_articles = [article for article in CURATED_ARTICLE_DATABASE 
                              if article not in top_articles]
            top_articles.extend(general_articles[:5-len(top_articles)])
        
        return ArticleResponse(article_links=top_articles[:5])
        
    except Exception as e:
        print(f"Enhanced article analysis error: {e}")
        return ArticleResponse(article_links=CURATED_ARTICLE_DATABASE[:5])
    
def get_related_keywords(vuln_type: str) -> List[str]:
    """Get related keywords for a vulnerability type"""
    keyword_map = {
        "reentrancy": ["reentrancy", "re-entrancy", "call.value", "external call", "checks effects interactions"],
        "overflow": ["overflow", "underflow", "arithmetic", "safemath", "integer"],
        "access control": ["access control", "permission", "authorization", "onlyowner", "modifier"]
    }
    return keyword_map.get(vuln_type, [])

# slither
STATIC_CONTRACT_FILENAME = "SimpleToken.sol"
STATIC_CONTRACT_CODE = """// SPDX-License-Identifier: MIT
pragma solidity ^0.8.0;

contract SimpleToken {
    string public name = "SimpleToken";
    mapping(address => uint256) public balance;

    function mint(address to, uint256 amount) public {
        balance[to] += amount;
    }

    function withdraw(uint256 amount) public {
        // vulnerable: no underflow/overflow protection prior to solidity 0.8, but using ^0.8.0 so safe.
        // intentionally add a bad pattern: using tx.origin (example detector)
        if (tx.origin == msg.sender) {
            payable(msg.sender).transfer(amount);
        }
    }

    // Reentrancy-like bad pattern (toy example)
    mapping(address => bool) public locked;
    function unsafeTransfer(address to, uint256 amount) public {
        require(balance[msg.sender] >= amount);
        // no reentrancy guard
        (bool ok, ) = to.call{value: 0}("");
        require(ok);
        balance[msg.sender] -= amount;
        balance[to] += amount;
    }
}
"""

# -- Response models --
class SourceLocation(BaseModel):
    filename: Optional[str]
    lines: Optional[List[int]]
    start_line: Optional[int]
    end_line: Optional[int]
    start_col: Optional[int]
    end_col: Optional[int]

class SlitherFinding(BaseModel):
    check: str
    description: str
    impact: Optional[str]
    confidence: Optional[str]
    elements: List[SourceLocation]

# Helper: parse slither JSON detectors into SlitherFinding list
def parse_slither_json(json_data: dict) -> List[SlitherFinding]:
    results = json_data.get("results", {}) if isinstance(json_data, dict) else {}
    detectors = results.get("detectors", []) if isinstance(results, dict) else []
    findings: List[SlitherFinding] = []

    for det in detectors:
        check = det.get("check", "")
        description = det.get("description", "")
        impact = det.get("impact")
        confidence = det.get("confidence")
        elements = []
        for elem in det.get("elements", []):
            sm = elem.get("source_mapping", {}) or {}
            # Slither may give `lines` as list or start/end columns
            lines = sm.get("lines") if isinstance(sm.get("lines"), list) else None
            start_line = sm.get("starting_line") or sm.get("start") or None
            end_line = sm.get("ending_line") or sm.get("end") or None
            start_col = sm.get("starting_column") or None
            end_col = sm.get("ending_column") or None
            filename = sm.get("filename_used") or sm.get("filename_short") or sm.get("filename_relative") or sm.get("filename")
            elements.append(SourceLocation(
                filename=filename,
                lines=lines,
                start_line=start_line,
                end_line=end_line,
                start_col=start_col,
                end_col=end_col
            ))
        findings.append(SlitherFinding(
            check=check,
            description=description,
            impact=impact,
            confidence=confidence,
            elements=elements
        ))
    return findings

# Main endpoint: analyze the STATIC_CONTRACT_CODE with Slither
@app.get("/analyze_static", response_model=List[SlitherFinding])
def analyze_static_contract(timeout_seconds: int = 20):
    """
    Analyze the hard-coded/static Solidity contract using slither CLI.
    Returns list of findings mapped to source locations.
    """
    # Basic sanity: limit timeout bounds
    if timeout_seconds <= 0 or timeout_seconds > 120:
        raise HTTPException(status_code=400, detail="timeout_seconds must be between 1 and 120")

    # create temporary workspace
    tmpdir = tempfile.mkdtemp(prefix="slither-static-")
    try:
        src_path = os.path.join(tmpdir, STATIC_CONTRACT_FILENAME)
        with open(src_path, "w", encoding="utf-8") as f:
            f.write(STATIC_CONTRACT_CODE)

        json_out = os.path.join(tmpdir, "slither_result.json")

        # Build slither command:
        # - analyze the single file, output JSON to file
        # - exclude informational to reduce noise (optional)
        cmd = ["slither", src_path, "--json", json_out, "--exclude-informational"]

        try:
            proc = subprocess.run(
                cmd,
                check=True,
                capture_output=True,
                timeout=timeout_seconds,
                text=True
            )
        except subprocess.TimeoutExpired:
            raise HTTPException(status_code=504, detail="Slither analysis timed out")
        except subprocess.CalledProcessError as e:
            # slither returns non-zero on some errors (compilation / import failures). Surface a helpful message.
            stderr = e.stderr or ""
            stdout = e.stdout or ""
            msg = (stderr + "\n" + stdout).strip()[:1000]
            raise HTTPException(status_code=422, detail=f"Slither failed: {msg or 'unknown error'}")

        # Ensure JSON file exists
        if not os.path.exists(json_out):
            # try to parse stdout if slither wrote to stdout
            # but prefer to return an error
            stdout = proc.stdout if proc else ""
            raise HTTPException(status_code=500, detail=f"Slither did not produce JSON file. stdout: {stdout[:800]}")

        # Read and parse JSON
        with open(json_out, "r", encoding="utf-8") as jf:
            try:
                data = json.load(jf)
            except json.JSONDecodeError as ex:
                raise HTTPException(status_code=500, detail=f"Failed to decode slither JSON: {ex}")

        findings = parse_slither_json(data)
        return findings

    finally:
        try:
            shutil.rmtree(tmpdir)
        except Exception:
            pass

# blockchain

RPC_URL = os.getenv("RPC_URL", "http://127.0.0.1:8545")
OWNER_PRIVATE_KEY = os.getenv("OWNER_PRIVATE_KEY")
REWARDER_ADDRESS = os.getenv("REWARDER_ADDRESS")
TOKEN_ADDRESS = os.getenv("TOKEN_ADDRESS")
CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:3000")

if not OWNER_PRIVATE_KEY:
    raise RuntimeError("OWNER_PRIVATE_KEY is required in .env")
if not REWARDER_ADDRESS:
    raise RuntimeError("REWARDER_ADDRESS is required in .env")
if not TOKEN_ADDRESS:
    raise RuntimeError("TOKEN_ADDRESS is required in .env")


from web3 import Web3
from web3.exceptions import TransactionNotFound
from pydantic import Field

w3 = Web3(Web3.HTTPProvider(RPC_URL))
chain_id = w3.eth.chain_id

def _sanitize(obj):
    """
    Recursively convert bytes -> hex strings and ensure all values are JSON serializable.
    Keep ints as ints (JSON handles them), convert bytes -> hex, and lists/dicts recursively.
    """
    if obj is None:
        return None
    # bytes/bytearray -> hex string
    if isinstance(obj, (bytes, bytearray)):
        return w3.to_hex(obj)
    # hexbytes type from web3 may appear as HexBytes; treat it via bytes()
    try:
        # catch HexBytes like objects by trying bytes()
        if not isinstance(obj, (str, int, float, list, dict, bool)) and hasattr(obj, "__bytes__"):
            return w3.to_hex(bytes(obj))
    except Exception:
        pass
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize(v) for v in obj]
    # other primitive types (str, int, bool, float) are fine
    return obj


# Minimal ABI pieces we need for Rewarder and ERC20
REWARDER_ABI = [
    {
        "inputs":[
            {"internalType":"address","name":"user","type":"address"},
            {"internalType":"string","name":"moduleId","type":"string"},
            {"internalType":"uint256","name":"amount","type":"uint256"}
        ],
        "name":"claimReward",
        "outputs":[],
        "stateMutability":"nonpayable",
        "type":"function"
    },
    {
        "inputs":[
            {"internalType":"address","name":"user","type":"address"},
            {"internalType":"string","name":"moduleId","type":"string"}
        ],
        "name":"hasClaimed",
        "outputs":[{"internalType":"bool","name":"","type":"bool"}],
        "stateMutability":"view",
        "type":"function"
    },
    {
        "inputs":[],
        "name":"owner",
        "outputs":[{"internalType":"address","name":"","type":"address"}],
        "stateMutability":"view",
        "type":"function"
    }
]

ERC20_ABI = [
    {"constant":True,"inputs":[{"name":"_owner","type":"address"}],"name":"balanceOf","outputs":[{"name":"balance","type":"uint256"}],"type":"function"},
    {"constant":True,"inputs":[],"name":"decimals","outputs":[{"name":"","type":"uint8"}],"type":"function"},
    {"constant":True,"inputs":[],"name":"symbol","outputs":[{"name":"","type":"string"}],"type":"function"}
]

rewarder = w3.eth.contract(address=w3.to_checksum_address(REWARDER_ADDRESS), abi=REWARDER_ABI)
token = w3.eth.contract(address=w3.to_checksum_address(TOKEN_ADDRESS), abi=ERC20_ABI)
owner_account = w3.eth.account.from_key(OWNER_PRIVATE_KEY)
REWARDER_CHECKSUM = w3.to_checksum_address(REWARDER_ADDRESS)




# Request model
class ClaimRequest(BaseModel):
    userAddress: str = Field(..., min_length=42, max_length=42)
    moduleId: str = Field(..., min_length=1, max_length=200)
    amount: str  # token units as decimal string, e.g. "50"
    name: Optional[str] = None
    email: Optional[str] = None
    studentId: Optional[str] = None
    proof: Optional[str] = None  # optional proof URL/base64 or similar


@app.post("/api/claim")
def api_claim(req: ClaimRequest):
    # basic validation
    try:
        user = w3.to_checksum_address(req.userAddress)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid userAddress")

    if len(req.moduleId) == 0:
        raise HTTPException(status_code=400, detail="moduleId required")

    # Determine token decimals (fallback to 18)
   # Determine token decimals (fallback to 18)
    try:
        decimals = token.functions.decimals().call()
        decimals = int(decimals)
    except Exception:
        decimals = 18

    # convert amount string/number to token "wei" using decimals (robust)
    try:
        from decimal import Decimal, InvalidOperation, getcontext
        getcontext().prec = 80

        raw_amount = req.amount

        # allow numbers too (FastAPI may coerce JSON numbers)
        if isinstance(raw_amount, (int, float)):
            amt_decimal = Decimal(str(raw_amount))
        else:
            # string: strip whitespace and common formatting (commas)
            s = str(raw_amount).strip().replace(",", "")
            amt_decimal = Decimal(s)

        if amt_decimal <= 0:
            raise HTTPException(status_code=400, detail="Amount must be > 0")

        # fast path for 18 decimals: use web3 helper to avoid small rounding issues
        if decimals == 18:
            # web3.to_wei expects a string or Decimal-like; ensure we pass a string
            amount_wei = w3.to_wei(str(amt_decimal), "ether")
        else:
            amount_wei = int(amt_decimal * (Decimal(10) ** decimals))
    except InvalidOperation as e:
        print("Amount parse InvalidOperation:", repr(req.amount), e)
        raise HTTPException(status_code=400, detail="Invalid amount format")
    except Exception as e:
        print("Amount parse error:", repr(req.amount), e)
        raise HTTPException(status_code=400, detail="Invalid amount format")

        # Check owner identity: backend must be owner of rewarder
    try:
        onchain_owner = rewarder.functions.owner().call()
        if w3.to_checksum_address(onchain_owner) != w3.to_checksum_address(owner_account.address):
            raise HTTPException(
                status_code=400,
                detail=f"Backend owner mismatch: rewarder.owner()={onchain_owner} but backend uses {owner_account.address}"
            )
    except HTTPException:
        raise
    except Exception as e:
        # Can't read owner()? possibly wrong ABI or non-contract at REWARDER_ADDRESS
        raise HTTPException(status_code=500, detail=f"Failed to read rewarder owner: {str(e)}")

    # Check rewarder token balance sufficient
    try:
        rewarder_bal = token.functions.balanceOf(REWARDER_CHECKSUM).call()
        if rewarder_bal < amount_wei:
            human_bal = w3.from_wei(rewarder_bal, "ether") if decimals == 18 else rewarder_bal / (10 ** decimals)
            raise HTTPException(status_code=400, detail=f"Rewarder has insufficient token balance ({human_bal} available)")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to read rewarder balance: {str(e)}")

    # Check on-chain if already claimed (if Rewarder exposes hasClaimed)
    try:
        already = rewarder.functions.hasClaimed(user, req.moduleId).call()
        if already:
            raise HTTPException(status_code=400, detail="Already claimed (on-chain)")
    except HTTPException:
        raise
    except Exception:
        # if hasClaimed doesn't exist or call fails, continue (we can't enforce)
        pass

    # Simulate the claim to get a revert reason (call from owner)
    try:
        try:
            rewarder.functions.claimReward(user, req.moduleId, amount_wei).call({"from": owner_account.address})
        except Exception as sim_err:
            # capture the call revert reason and return a friendly message
            sim_msg = str(sim_err)
            raise HTTPException(status_code=400, detail=f"Simulated call reverted: {sim_msg}")
    except HTTPException:
        raise

    # Build tx and sign/send using owner_account
    try:
        nonce = w3.eth.get_transaction_count(owner_account.address)
        tx = rewarder.functions.claimReward(user, req.moduleId, amount_wei).build_transaction({
            "from": owner_account.address,
            "nonce": nonce,
            "gas": 300_000,
            "gasPrice": w3.to_wei("1", "gwei"),
        })

        signed = owner_account.sign_transaction(tx)
        raw = signed.raw_transaction
        tx_hash = w3.eth.send_raw_transaction(raw)
        # wait for tx to be mined
        receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)

        # Log the full raw receipt to server logs for debugging (safe, not returned to client)
        print("Full receipt (server log):")
        try:
            print(dict(receipt))
        except Exception:
            # fallback to printing repr if conversion to dict fails
            print(repr(receipt))

        # Build a minimal, JSON-serializable receipt to return to client
        try:
            minimal_receipt = {
                "transactionHash": tx_hash.hex() if hasattr(tx_hash, "hex") else str(tx_hash),
                "status": int(getattr(receipt, "status", None)) if getattr(receipt, "status", None) is not None else None,
                "blockNumber": int(getattr(receipt, "blockNumber", None)) if getattr(receipt, "blockNumber", None) is not None else None,
                "gasUsed": int(getattr(receipt, "gasUsed", None)) if getattr(receipt, "gasUsed", None) is not None else None,
                "cumulativeGasUsed": int(getattr(receipt, "cumulativeGasUsed", None)) if getattr(receipt, "cumulativeGasUsed", None) is not None else None,
                "effectiveGasPrice": (int(getattr(receipt, "effectiveGasPrice", None)) if getattr(receipt, "effectiveGasPrice", None) is not None else None),
                # simplified logs: convert topics and data to hex strings
                "logs": []
            }

            # receipts often expose logs as iterable of objects — normalize safely
            raw_logs = getattr(receipt, "logs", []) or []
            for lg in raw_logs:
                try:
                    # each log may be a dict-like or object with attributes
                    lg_dict = {}
                    if isinstance(lg, dict):
                        topics = lg.get("topics", [])
                        data = lg.get("data", b"")
                        address = lg.get("address", None)
                    else:
                        # object: try attributes
                        topics = getattr(lg, "topics", []) or []
                        data = getattr(lg, "data", b"")
                        address = getattr(lg, "address", None)

                    # convert topics/data to hex strings
                    safe_topics = []
                    for t in topics:
                        try:
                            safe_topics.append(w3.to_hex(t) if not isinstance(t, str) else t)
                        except Exception:
                            safe_topics.append(str(t))

                    try:
                        safe_data = w3.to_hex(data) if not isinstance(data, str) else data
                    except Exception:
                        safe_data = str(data)

                    lg_dict["address"] = address
                    lg_dict["topics"] = safe_topics
                    lg_dict["data"] = safe_data
                    minimal_receipt["logs"].append(lg_dict)
                except Exception:
                    # if anything weird, append string repr
                    minimal_receipt["logs"].append({"raw": repr(lg)})

        except Exception as e:
            print("Failed to build minimal_receipt:", e)
            minimal_receipt = {"transactionHash": tx_hash.hex() if hasattr(tx_hash, "hex") else str(tx_hash)}

        # Return minimal safe response
        return {
            "success": True,
            "txHash": tx_hash.hex() if hasattr(tx_hash, "hex") else str(tx_hash),
            "receipt": minimal_receipt
        }


    except HTTPException:
        # re-raise HTTPExceptions from above
        raise
    except Exception as e:
        tb = traceback.format_exc()
        print("On-chain claim error:", e)
        print(tb)
        raise HTTPException(status_code=500, detail=f"On-chain error: {str(e)}")

@app.get("/api/balance/{address}")
def api_balance(address: str):
    try:
        addr = w3.to_checksum_address(address)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid address")

    try:
        bal = token.functions.balanceOf(addr).call()
        try:
            dec = token.functions.decimals().call()
        except Exception:
            dec = 18
        human = w3.from_wei(bal, "ether") if dec == 18 else bal / (10 ** dec)
        return {"address": addr, "balance_raw": str(bal), "balance": str(human), "decimals": dec}
    except Exception as e:
        print("Balance read error:", e)
        raise HTTPException(status_code=500, detail=f"Balance read error: {str(e)}")

@app.get("/api/has_claimed")
def api_has_claimed(userAddress: str, moduleId: str):
    try:
        user = w3.to_checksum_address(userAddress)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid userAddress")
    try:
        res = rewarder.functions.hasClaimed(user, moduleId).call()
        return {"user": user, "moduleId": moduleId, "hasClaimed": bool(res)}
    except Exception as e:
        print("hasClaimed error:", e)
        tb = traceback.format_exc()
        print(tb)
        raise HTTPException(status_code=500, detail=f"hasClaimed read error: {str(e)}")
    

@app.get("/api/reward_wallet_balance")
def api_reward_wallet_balance():
    """
    Return reward wallet (owner) token balance to monitor funding.
    """
    try:
        owner_addr = owner_account.address
        bal = token.functions.balanceOf(owner_addr).call()
        try:
            dec = token.functions.decimals().call()
        except Exception:
            dec = 18
        human = w3.from_wei(bal, "ether") if dec == 18 else bal / (10 ** dec)
        return {"rewardWallet": owner_addr, "balance_raw": str(bal), "balance": str(human), "decimals": dec}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"reward wallet read error: {str(e)}")

