from fastapi import APIRouter

from new.auth import Owner
from new.data_lifecycle import bump_generation, delete_owner_rows
from new.tasks import task_manager

router = APIRouter(tags=["me"])


@router.delete("/me")
async def delete_my_data(owner: Owner):
    bump_generation(owner)
    # Stop this owner's runs first, so nothing is written after the delete.
    await task_manager.stop_owner(owner)
    delete_owner_rows(owner)
    return {"status": "deleted"}
