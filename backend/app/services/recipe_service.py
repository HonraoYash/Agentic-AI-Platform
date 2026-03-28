"""Service layer for recipe CRUD and run logging."""
from __future__ import annotations

from datetime import datetime, timezone
from secrets import token_hex
from typing import Optional

from sqlalchemy.orm import Session

from app.models.database_models import Recipe, RecipeRun
from app.schemas.pydantic_models import RecipeCreate, RecipeUpdate


class RecipeService:
    """Service class for recipe operations."""

    @staticmethod
    def create_recipe(db: Session, payload: RecipeCreate) -> Recipe:
        recipe = Recipe(**payload.model_dump())
        db.add(recipe)
        db.commit()
        db.refresh(recipe)
        return recipe

    @staticmethod
    def list_recipes(db: Session, skip: int = 0, limit: int = 100) -> list[Recipe]:
        return db.query(Recipe).order_by(Recipe.id.desc()).offset(skip).limit(limit).all()

    @staticmethod
    def get_recipe(db: Session, recipe_id: int) -> Optional[Recipe]:
        return db.query(Recipe).filter(Recipe.id == recipe_id).first()

    @staticmethod
    def update_recipe(db: Session, recipe_id: int, payload: RecipeUpdate) -> Optional[Recipe]:
        recipe = db.query(Recipe).filter(Recipe.id == recipe_id).first()
        if not recipe:
            return None
        for field, value in payload.model_dump(exclude_unset=True).items():
            setattr(recipe, field, value)
        db.commit()
        db.refresh(recipe)
        return recipe

    @staticmethod
    def delete_recipe(db: Session, recipe_id: int) -> bool:
        recipe = db.query(Recipe).filter(Recipe.id == recipe_id).first()
        if not recipe:
            return False
        db.delete(recipe)
        db.commit()
        return True

    @staticmethod
    def start_recipe_run(db: Session, recipe_id: int, notes: str | None = None) -> Optional[RecipeRun]:
        recipe = db.query(Recipe).filter(Recipe.id == recipe_id).first()
        if not recipe:
            return None
        run = RecipeRun(
            recipe_id=recipe_id,
            run_id=token_hex(12),
            status="created",
            stage_logs=[
                {
                    "stage": "recipe_created",
                    "status": "ok",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "notes": notes or "Execution request accepted.",
                }
            ],
            run_metadata={
                "recipe_name": recipe.name,
                "recipe_type": recipe.recipe_type,
            },
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        return run

    @staticmethod
    def list_recipe_runs(db: Session, recipe_id: int, limit: int = 50) -> list[RecipeRun]:
        return (
            db.query(RecipeRun)
            .filter(RecipeRun.recipe_id == recipe_id)
            .order_by(RecipeRun.id.desc())
            .limit(limit)
            .all()
        )
