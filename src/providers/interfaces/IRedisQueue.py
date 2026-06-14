from abc import ABC, abstractmethod
from typing import Optional


class IRedisQueue(ABC):
    """Interface for Redis-backed PDF processing queue."""

    @abstractmethod
    def enqueue_pdf(
        self,
        *,
        data_source_id: int,
        total_pages: int,
        img_pages: int,
        text_pages: int,
        file_path: str,
    ) -> None:
        """
        Adds a PDF task to the priority queue (Sorted Set).

        The priority is calculated automatically based on page composition.
        """
        raise NotImplementedError

    @abstractmethod
    def get_next_tasks(self, count: int = 20) -> list[dict]:
        """
        Retrieves the next N tasks with lowest priority scores (ZPOPMIN).

        Returns:
            list[dict]: List of task payloads ordered by priority.
        """
        raise NotImplementedError

    @abstractmethod
    def update_priority(self, *, data_source_id: int, discount: int) -> None:
        """
        Decrements the priority score for a task (makes it higher priority).

        Used to prevent starvation of long-queued items.
        """
        raise NotImplementedError

    @abstractmethod
    def delete_task(self, *, data_source_id: int) -> None:
        """
        Removes a task from the queue entirely.
        """
        raise NotImplementedError

    @abstractmethod
    def acquire_semaphore(self, *, key: str, ttl: int) -> bool:
        """
        Intenta adquirir un semáforo distribuido vía SETNX.

        Returns:
            True si se adquirió el lock, False si ya estaba tomado.
        """
        raise NotImplementedError

    @abstractmethod
    def release_semaphore(self, *, key: str) -> None:
        """
        Libera el semáforo distribuido.
        """
        raise NotImplementedError
