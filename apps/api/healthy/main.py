from collections.abc import AsyncIterator
from contextlib import ExitStack, asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response

from healthy.infrastructure.config import Settings
from healthy.infrastructure.database import Database
from healthy.local_data import database_operation_lock
from healthy.presentation.api import router
from healthy.presentation.error_codes import error_code_headers


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved_settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        with ExitStack() as stack:
            if resolved_settings.environment != "test":
                stack.enter_context(database_operation_lock(resolved_settings.database_url))
            try:
                yield
            finally:
                # Close pooled SQLite connections on shutdown, while the operation
                # lock is still held, instead of leaving them to the garbage collector.
                app.state.database.dispose()

    app = FastAPI(
        title="Healthy API",
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    app.state.database = Database(resolved_settings.database_url)

    @app.exception_handler(RequestValidationError)
    async def safe_request_validation_error(
        _request: Request,
        _error: RequestValidationError,
    ) -> JSONResponse:
        # Pydantic validation details can include the rejected input. A generic
        # response prevents submitted credentials from being reflected.
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"detail": "Invalid request"},
            headers=error_code_headers("Invalid request"),
        )

    @app.exception_handler(HTTPException)
    async def coded_http_error(request: Request, error: HTTPException) -> Response:
        response = await http_exception_handler(request, error)
        response.headers.update(error_code_headers(error.detail))
        return response

    app.include_router(router)
    return app


app = create_app()
