"""One router per area of the app. app.py includes them in ROUTERS order."""

from aidwatch.web.routes import auth, briefing, briefs, feed, health, newsletters, prospects, review, runs, settings

ROUTERS = [
    health.router,
    auth.router,
    feed.router,
    briefs.router,
    briefing.router,
    review.router,
    newsletters.router,
    runs.router,
    settings.router,
    prospects.router,
]
