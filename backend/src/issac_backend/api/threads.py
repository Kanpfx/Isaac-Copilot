from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from ..chat.runs import ChatRuns, RunInProgress
from ..chat.schemas import ChatThread, ThreadSummary, ThreadUpdate
from ..chat.store import ChatStore


def threads_router(store: ChatStore, runs: ChatRuns) -> APIRouter:
    router = APIRouter(prefix="/api/threads")

    @router.get("", response_model_exclude_none=True)
    def threads(q: Annotated[str, Query(max_length=256)] = "") -> list[ThreadSummary]:
        return store.list_threads(q.strip())

    @router.get("/{thread_id}", response_model_exclude_none=True)
    def thread(thread_id: str) -> ChatThread:
        result = store.thread(thread_id)
        if result is None:
            raise HTTPException(404, "Thread not found")
        return result

    @router.patch("/{thread_id}", response_model_exclude_none=True)
    def update_thread(thread_id: str, changes: ThreadUpdate) -> ThreadSummary:
        if not changes.model_dump(exclude_none=True):
            raise HTTPException(422, "A thread update is required")
        result = store.update_thread(thread_id, changes)
        if result is None:
            raise HTTPException(404, "Thread not found")
        return result

    @router.delete("/{thread_id}", status_code=204)
    async def delete_thread(thread_id: str) -> None:
        try:
            await runs.delete_thread(thread_id)
        except RunInProgress as error:
            raise HTTPException(409, "The thread is active") from error

    return router
