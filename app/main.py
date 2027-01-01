from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from slowapi.middleware import SlowAPIMiddleware

from app.core import cors, jobs, openapi
from app.core.body_deadline import BodyDeadlineMiddleware
from app.core.body_limit import BodyLimitMiddleware
from app.core.config import settings
from app.core.error_tracking import init_error_tracking
from app.core.errors import problem_doc, problem_response, register_error_handlers
from app.core.features import router as features_router
from app.core.health import HealthRead, ReadinessRead, run_readiness_checks
from app.core.idempotent_route import set_identity_resolver
from app.core.load_shedding import LoadSheddingMiddleware
from app.core.rate_limit import limiter
from app.core.request_id import RequestIdMiddleware
from app.core.security_headers import SecurityHeadersMiddleware
from app.core.security_txt import router as security_txt_router
from app.core.structured_logs import configure_logging
from app.core.tracing import TracingMiddleware, init_tracing, instrument_engine
from app.core.unexpected_error import UnexpectedErrorMiddleware
from app.db.session import engine
from app.modules.admin.admin_login_router import router as admin_login_router
from app.modules.admin.admin_router import router as admin_router
from app.modules.admin.look_alike_router import router as look_alike_router
from app.modules.admin.numbers_router import router as numbers_router
from app.modules.admin.rate_report_router import router as admin_rate_report_router
from app.modules.admin.report_clock_router import router as report_clock_router
from app.modules.admin.report_router import router as report_router
from app.modules.admin.takedown_router import router as admin_takedown_router
from app.modules.auth.attribution_router import router as attribution_router
from app.modules.auth.dependencies import idempotency_identity
from app.modules.auth.device_router import router as devices_router
from app.modules.auth.passkey_router import router as passkey_login_router
from app.modules.auth.push_router import router as alert_browsers_router
from app.modules.auth.return_lock_router import router as return_lock_router
from app.modules.auth.router import router as auth_router
from app.modules.campaigns.alert_router import router as campaign_alerts_router
from app.modules.campaigns.application_router import router as applications_router
from app.modules.campaigns.brief_router import router as brief_drafts_router
from app.modules.campaigns.invitation_router import router as invitations_router
from app.modules.campaigns.offer_router import router as offers_router
from app.modules.campaigns.report_router import router as campaign_report_router
from app.modules.campaigns.router import router as campaigns_router
from app.modules.campaigns.template_router import router as campaign_templates_router
from app.modules.deal_memo import direct_offer_notices
from app.modules.deal_memo.calendar_router import router as deal_calendar_router
from app.modules.deal_memo.check_router import router as deal_check_router
from app.modules.deal_memo.content_library_router import router as content_library_router
from app.modules.deal_memo.deal_card_router import router as deal_cards_router
from app.modules.deal_memo.delivery_router import router as delivery_router
from app.modules.deal_memo.direct_offer_router import (
    link_login_router as direct_offer_login_router,
)
from app.modules.deal_memo.direct_offer_router import (
    link_router as direct_offer_link_router,
)
from app.modules.deal_memo.direct_offer_router import router as direct_offers_router
from app.modules.deal_memo.direct_offer_router import (
    send_router as direct_offer_send_router,
)
from app.modules.deal_memo.draft_router import router as draft_router
from app.modules.deal_memo.feedback_router import router as feedback_router
from app.modules.deal_memo.note_router import router as notes_router
from app.modules.deal_memo.proof_router import router as proof_router
from app.modules.deal_memo.record_router import router as deal_record_router
from app.modules.deal_memo.repeat_router import router as repeat_router
from app.modules.deal_memo.response_times_router import router as response_times_router
from app.modules.deal_memo.router import router as deal_memos_router
from app.modules.deal_memo.shipment_router import router as shipment_router
from app.modules.disputes.router import router as disputes_router
from app.modules.insights.city_figures_router import router as city_figures_router
from app.modules.insights.rate_guidance_router import router as rate_guidance_router
from app.modules.insights.rate_report_router import router as rate_report_router
from app.modules.matching.creator_list_router import router as creator_lists_router
from app.modules.matching.router import router as matching_router
from app.modules.matching.search_router import router as search_router
from app.modules.matching.similar_router import router as similar_router
from app.modules.matching.words_router import router as words_router
from app.modules.me.account_deletion_router import router as account_deletion_router
from app.modules.me.agent_token_router import router as agent_token_router
from app.modules.me.attention_router import router as attention_router
from app.modules.me.export_router import download_router as export_download_router
from app.modules.me.export_router import router as export_router
from app.modules.me.features_router import router as my_features_router
from app.modules.me.handover_router import router as handover_router
from app.modules.me.passkey_reset_router import router as passkey_reset_router
from app.modules.me.passkey_router import router as passkey_router
from app.modules.me.phone_change_router import router as phone_change_router
from app.modules.me.recovery_code_router import router as recovery_code_router
from app.modules.me.return_domain_router import router as return_domain_router
from app.modules.me.session_list_router import router as session_list_router
from app.modules.me.session_router import router as session_router
from app.modules.me.step_up_router import router as step_up_router
from app.modules.me.team_router import router as team_router
from app.modules.me.vouch_router import router as vouch_router
from app.modules.notifications.preference_router import (
    router as notification_preferences_router,
)
from app.modules.notifications.reach_router import router as alerts_router
from app.modules.notifications.router import router as notifications_router
from app.modules.passport.media_kit_router import router as media_kit_router
from app.modules.passport.public_router import router as public_router
from app.modules.payment_status.brand_router import router as reliability_router
from app.modules.payment_status.bulk_router import router as bulk_payments_router
from app.modules.payment_status.correction_router import router as correction_router
from app.modules.payment_status.mine_router import router as my_payments_router
from app.modules.payment_status.received_less_router import router as less_router
from app.modules.payment_status.router import router as payment_router
from app.modules.payment_status.sent_again_router import router as sent_again_router
from app.modules.payment_status.upi_router import router as upi_router
from app.modules.profiles.availability_router import router as availability_router
from app.modules.profiles.brand_domain_router import router as brand_domain_router
from app.modules.profiles.connection_router import meta_router as meta_callbacks_router
from app.modules.profiles.connection_router import router as connections_router
from app.modules.profiles.profile_router import brand_router, creator_router
from app.modules.profiles.rate_card_router import router as rate_card_router
from app.modules.safety.block_router import router as block_router
from app.modules.safety.takedown_router import router as takedown_router

# Before the app exists, so the error tracker sees it built (D-074). Off
# unless SENTRY_DSN is set.
# JSON lines in production, before anything logs (D-102).
configure_logging(settings.log_format)
init_error_tracking(settings)
# Direct offers never start on with placeholder notice wording (D-189,
# constraint 6): the switch alone then tells clients the truth.
direct_offer_notices.refuse_switch_without_wording(settings.direct_offers_enabled)

# The API describes itself at /docs, /redoc and /openapi.json everywhere but
# production (D-044). The frontend builds from the committed copy in
# docs/api/openapi.json and from staging; in production the pages would only
# hand strangers a map of every endpoint.
API_DOCS_PUBLIC = settings.environment != "production"

app = FastAPI(
    title="NicheConnect TN API",
    # Starts the job runner when RUN_JOBS=true (D-060).
    lifespan=jobs.lifespan,
    openapi_url="/openapi.json" if API_DOCS_PUBLIC else None,
    docs_url="/docs" if API_DOCS_PUBLIC else None,
    redoc_url="/redoc" if API_DOCS_PUBLIC else None,
)
# Every error in the API document in our one format, validation included.
openapi.install(app)

app.state.limiter = limiter
# Retries are grouped by the account that sent them, so a refreshed token
# does not turn a retry into a second request.
set_identity_resolver(idempotency_identity)
# Every error, including 429 from the rate limiter, uses Problem Details.
register_error_handlers(app)
# Middleware wraps in reverse order of adding: the last one added sees each
# request first and each response last. tests/test_main.py pins the order.
#
# Added before the rate limiter, which puts it *inside* it: an oversized
# request is still counted against the sender's limit, so a flood of them
# earns a 429 rather than an endless stream of cheap 413s.
app.add_middleware(BodyLimitMiddleware)
app.add_middleware(SlowAPIMiddleware)
# Overload becomes a quick 503 "busy" instead of a freeze (D-093). Outside
# the rate limiter, so a request turned away costs no Valkey round trip;
# inside the error, CORS, request-ID and security layers, so the 503 carries
# all of them.
app.add_middleware(
    LoadSheddingMiddleware,
    max_in_flight=settings.max_in_flight_requests,
    queue_ms=settings.busy_queue_ms,
)
# Outside the load shedder, so a body still arriving holds a waiting
# connection, never one of its places: a slow sender used to hold a place
# for as long as it liked, and a few of them made everyone "busy" (D-229).
# Inside the error, CORS, request-ID and security layers, so its 408
# carries all of them.
app.add_middleware(
    BodyDeadlineMiddleware,
    read_seconds=settings.body_read_seconds,
    gap_seconds=settings.body_gap_seconds,
)
# Outside the rate limiter and the body limit, so a crash in either (Redis
# down, say) still becomes our usual 500, not a bare one (D-045).
app.add_middleware(UnexpectedErrorMiddleware)
# Which websites may call us from a browser (D-044). Outside everything that
# can refuse or fail, so a 413, 429 or 500 still reaches the dashboard in a
# form it can read. A browser's preflight is answered here, before the rate
# limiter; slowapi already let every OPTIONS request through unlimited.
cors.install(app)
# Every response gets X-Request-ID.
app.add_middleware(RequestIdMiddleware)
# Added last so it wraps everything, including the 413, 429 and 500 that the
# middlewares above generate on their own.
app.add_middleware(SecurityHeadersMiddleware)
# Tracing (D-094), only when TRACES_ENDPOINT is set. Outermost of all, so a
# request's span covers everything, a 503 "busy" or a 500 included; and each
# database query inside it becomes a child span.
tracer_provider = init_tracing(settings)
if tracer_provider is not None:
    app.add_middleware(TracingMiddleware, tracer_provider=tracer_provider)
    instrument_engine(engine, tracer_provider)

app.include_router(security_txt_router)
app.include_router(features_router)
app.include_router(auth_router)
app.include_router(session_router)
app.include_router(session_list_router)
app.include_router(vouch_router)
app.include_router(recovery_code_router)
app.include_router(return_lock_router)
app.include_router(return_domain_router)
app.include_router(agent_token_router)
app.include_router(team_router)
app.include_router(handover_router)
app.include_router(step_up_router)
app.include_router(phone_change_router)
app.include_router(account_deletion_router)
app.include_router(passkey_router)
app.include_router(passkey_reset_router)
app.include_router(passkey_login_router)
app.include_router(admin_login_router)
app.include_router(brand_router)
app.include_router(creator_router)
# Privacy: download everything we hold about you.
app.include_router(export_router)
app.include_router(my_features_router)
app.include_router(export_download_router)
app.include_router(attention_router)
# Public: the Creator Passport, readable without logging in.
app.include_router(public_router)
# Public: city figures for city pages (D-078).
app.include_router(city_figures_router)
app.include_router(rate_report_router)
app.include_router(rate_card_router)
app.include_router(availability_router)
app.include_router(brand_domain_router)
app.include_router(block_router)
app.include_router(takedown_router)
app.include_router(similar_router)
app.include_router(search_router)
app.include_router(words_router)
app.include_router(creator_lists_router)
app.include_router(campaign_alerts_router)
app.include_router(shipment_router)
app.include_router(content_library_router)
app.include_router(feedback_router)
app.include_router(draft_router)
app.include_router(connections_router)
app.include_router(meta_callbacks_router)
app.include_router(report_router)
app.include_router(admin_router)
app.include_router(look_alike_router)
app.include_router(numbers_router)
app.include_router(report_clock_router)
app.include_router(admin_takedown_router)
app.include_router(admin_rate_report_router)
app.include_router(attribution_router)
app.include_router(media_kit_router)
app.include_router(rate_guidance_router)
app.include_router(campaigns_router)
app.include_router(brief_drafts_router)
app.include_router(campaign_templates_router)
app.include_router(campaign_report_router)
app.include_router(applications_router)
app.include_router(invitations_router)
app.include_router(offers_router)
app.include_router(notifications_router)
app.include_router(devices_router)
app.include_router(alert_browsers_router)
app.include_router(alerts_router)
app.include_router(notification_preferences_router)
app.include_router(deal_memos_router)
app.include_router(deal_cards_router)
app.include_router(deal_record_router)
app.include_router(deal_calendar_router)
app.include_router(deal_check_router)
app.include_router(repeat_router)
# Direct offers (D-189): the creator's own, the public link, and its login.
app.include_router(direct_offer_send_router)
app.include_router(direct_offers_router)
app.include_router(direct_offer_link_router)
app.include_router(direct_offer_login_router)
app.include_router(notes_router)
app.include_router(proof_router)
app.include_router(payment_router)
app.include_router(less_router)
app.include_router(correction_router)
app.include_router(sent_again_router)
app.include_router(upi_router)
app.include_router(bulk_payments_router)
app.include_router(my_payments_router)
app.include_router(reliability_router)
app.include_router(delivery_router)
app.include_router(response_times_router)
app.include_router(disputes_router)
app.include_router(matching_router)


@app.get(
    "/healthz",
    response_model=HealthRead,
    summary="Liveness check",
    description=(
        "Answers as long as the process is running, without touching the "
        "database or Redis. For a deployment platform deciding whether to "
        "restart it."
    ),
    responses={429: problem_doc("Too many requests; see the Retry-After header")},
)
def healthz() -> HealthRead:
    """Liveness check — is the process up at all."""
    return HealthRead(status="ok")


@app.get(
    "/readyz",
    summary="Readiness check",
    description=(
        "Reports whether the database and Redis are reachable. Returns 503 "
        "while either is down, so a deployment platform stops sending traffic."
    ),
    # Explicit, because the 503 is returned as a response object rather than
    # this model, and FastAPI would otherwise read the union as the model.
    response_model=ReadinessRead,
    responses={
        429: problem_doc("Too many requests; see the Retry-After header"),
        503: problem_doc("The database or Redis cannot be reached"),
    },
)
def readyz(request: Request) -> JSONResponse | ReadinessRead:
    """Readiness check — can this process actually serve requests?"""
    checks = run_readiness_checks()
    results = {check.name: "ok" if check.ok else "unavailable" for check in checks}
    failed = [check.name for check in checks if not check.ok]
    if failed:
        return problem_response(
            request,
            status=HTTPStatus.SERVICE_UNAVAILABLE,
            code="not_ready",
            title="The service is not ready to take requests",
            detail=f"Unavailable: {', '.join(sorted(failed))}.",
        )
    return ReadinessRead(status="ready", checks=results)
