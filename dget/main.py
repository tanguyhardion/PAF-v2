import os
import json
import logging
import markdown as md_parser
from contextlib import asynccontextmanager
from typing import Optional

from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, Request, Query, BackgroundTasks
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from dget.config import load_config
from dget.db import (
    init_db,
    get_items,
    get_item_by_id,
    get_digest,
    get_all_digests
)
from dget.scheduler import init_scheduler, run_ingestion_job, get_scheduler_status

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("dget.main")

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: init db & scheduler
    init_db()
    try:
        init_scheduler()
    except Exception as e:
        logger.warning(f"Could not start background scheduler: {e}")
    yield
    # Shutdown

app = FastAPI(title="D.GET Intelligence Feed", lifespan=lifespan)

# Template setup
templates = Jinja2Templates(directory="templates")

# Helper filter to parse json in templates
def parse_json(value: str):
    try:
        return json.loads(value)
    except Exception:
        return {}

templates.env.filters["parse_json"] = parse_json

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    config = load_config()
    items = get_items(limit=30)
    digests = get_all_digests(limit=10)
    
    # Load today's digest if available
    from datetime import datetime
    today = datetime.now().strftime("%Y-%m-%d")
    latest_digest = get_digest(today)
    if not latest_digest and digests:
        latest_digest = get_digest(digests[0]["date"])

    digest_html = ""
    if latest_digest:
        digest_html = md_parser.markdown(latest_digest["markdown_content"], extensions=["tables", "fenced_code"])

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "items": items,
            "themes": config.themes,
            "industries": config.industries,
            "digests": digests,
            "current_digest": latest_digest,
            "current_digest_html": digest_html,
            "status": get_scheduler_status()
        }
    )

@app.get("/items", response_class=HTMLResponse)
async def list_items(
    request: Request,
    query: Optional[str] = Query(None),
    theme: Optional[str] = Query(None),
    industry: Optional[str] = Query(None),
    date: Optional[str] = Query(None),
    min_score: Optional[float] = Query(None)
):
    items = get_items(
        query=query,
        theme=theme,
        industry=industry,
        date=date,
        min_score=min_score,
        limit=50
    )
    return templates.TemplateResponse(
        request=request,
        name="partials/item_list.html",
        context={"items": items}
    )

@app.get("/items/{item_id}", response_class=HTMLResponse)
async def item_detail(request: Request, item_id: int):
    item = get_item_by_id(item_id)
    if not item:
        return HTMLResponse("<div class='p-4 text-red-500'>Item not found.</div>", status_code=404)
    
    breakdown = parse_json(item["score_breakdown_json"])
    return templates.TemplateResponse(
        request=request,
        name="partials/item_modal.html",
        context={"item": item, "breakdown": breakdown}
    )

@app.get("/digest/{target_date}", response_class=HTMLResponse)
async def view_digest(request: Request, target_date: str):
    digest = get_digest(target_date)
    if not digest:
        return HTMLResponse(
            f"<div class='text-gray-400 p-8 text-center italic'>No digest generated for {target_date}.</div>"
        )
    html_content = md_parser.markdown(digest["markdown_content"], extensions=["tables", "fenced_code"])
    return templates.TemplateResponse(
        request=request,
        name="partials/digest_content.html",
        context={"digest": digest, "html_content": html_content}
    )

@app.post("/run", response_class=HTMLResponse)
async def trigger_run(request: Request, background_tasks: BackgroundTasks):
    status = get_scheduler_status()
    if not status.get("is_running"):
        background_tasks.add_task(run_ingestion_job)
    return templates.TemplateResponse(
        request=request,
        name="partials/run_button.html",
        context={"status": {"is_running": True}}
    )

@app.get("/run/status", response_class=HTMLResponse)
async def check_run_status(request: Request):
    status = get_scheduler_status()
    return templates.TemplateResponse(
        request=request,
        name="partials/run_button.html",
        context={"status": status}
    )

