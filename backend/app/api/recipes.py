"""API endpoints for no-code recipe management."""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.pydantic_models import (
    RecipeCreate,
    RecipeResponse,
    RecipeRunResponse,
    RecipeUpdate,
)
from app.services.recipe_executor import RecipeExecutor
from app.services.recipe_service import RecipeService

router = APIRouter(prefix="/recipes", tags=["recipes"])


@router.get("/types")
async def get_recipe_types():
    """List supported recipe types and default template metadata."""
    return {
        "types": [
            {
                "id": "knowledge_base",
                "name": "Knowledge Base Recipe",
                "description": "Ingest documents, extract metadata, generate embeddings, and publish to a vector DB.",
                "tiles": [
                    "Data Source",
                    "Dataset",
                    "Data Processing",
                    "Knowledge Base",
                ],
            }
        ]
    }


@router.post("/", response_model=RecipeResponse, status_code=status.HTTP_201_CREATED)
async def create_recipe(payload: RecipeCreate, db: Session = Depends(get_db)):
    """Create a new recipe."""
    return RecipeService.create_recipe(db, payload)


@router.get("/", response_model=list[RecipeResponse])
async def list_recipes(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    """List recipes."""
    return RecipeService.list_recipes(db, skip=skip, limit=limit)


@router.get("/{recipe_id}", response_model=RecipeResponse)
async def get_recipe(recipe_id: int, db: Session = Depends(get_db)):
    """Get recipe by ID."""
    recipe = RecipeService.get_recipe(db, recipe_id)
    if not recipe:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recipe not found.")
    return recipe


@router.put("/{recipe_id}", response_model=RecipeResponse)
async def update_recipe(recipe_id: int, payload: RecipeUpdate, db: Session = Depends(get_db)):
    """Update recipe."""
    recipe = RecipeService.update_recipe(db, recipe_id, payload)
    if not recipe:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recipe not found.")
    return recipe


@router.delete("/{recipe_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_recipe(recipe_id: int, db: Session = Depends(get_db)):
    """Delete recipe."""
    deleted = RecipeService.delete_recipe(db, recipe_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recipe not found.")


@router.post("/{recipe_id}/run", response_model=RecipeRunResponse, status_code=status.HTTP_201_CREATED)
async def run_recipe(recipe_id: int, db: Session = Depends(get_db)):
    """Start and execute recipe run with stage-level logging."""
    run = RecipeService.start_recipe_run(
        db,
        recipe_id=recipe_id,
        notes="Run created and queued for execution.",
    )
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recipe not found.")
    executor = RecipeExecutor(db)
    executed = executor.execute_recipe_run(recipe_id=recipe_id, run_id=run.run_id)
    if not executed:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Recipe run execution failed.")
    return executed


@router.get("/{recipe_id}/runs", response_model=list[RecipeRunResponse])
async def get_recipe_runs(recipe_id: int, db: Session = Depends(get_db)):
    """List runs for a recipe."""
    recipe = RecipeService.get_recipe(db, recipe_id)
    if not recipe:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recipe not found.")
    return RecipeService.list_recipe_runs(db, recipe_id)
