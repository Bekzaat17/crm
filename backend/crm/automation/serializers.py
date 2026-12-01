from .recipes import RECIPES


def recipe_data(recipe):
    return {
        "code": recipe.code,
        "title": recipe.title,
        "description": recipe.description,
        "repeatable": recipe.repeatable,
        "params": [p.describe() for p in recipe.params],
    }


def scenario_data(scenario, active_stage_ids):
    recipe = RECIPES.get(scenario.recipe)
    stage = scenario.params.get("stage")
    return {
        "id": str(scenario.id),
        "recipe": scenario.recipe,
        "title": recipe.title if recipe else scenario.recipe,
        "description": recipe.description if recipe else "",
        "enabled": scenario.enabled,
        "params": scenario.params,
        "version": scenario.version,
        # Этап сценария архивирован: сценарий больше не срабатывает.
        "problem": (
            "Этап в архиве — выберите другой."
            if stage and stage not in active_stage_ids
            else ""
        ),
    }


def run_data(run):
    return {
        "id": run.id,
        "title": run.title,
        "summary": run.summary,
        "created_at": run.created_at.isoformat(),
    }
