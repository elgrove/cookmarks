import hashlib
import json
from decimal import Decimal
from typing import ClassVar

from app.services.ai.base import AIProvider, EmbedTask, ModelRole, Usage
from app.services.extraction.utils import source_words
from app.services.prompts import (
    BOOK_KEYWORDS_PROMPT,
    DEDUPLICATE_INGREDIENTS_PROMPT,
    DEDUPLICATE_KEYWORDS_PROMPT,
    IMAGE_MATCH_CHECK_PROMPT,
    KEYWORD_CLASSIFICATION_PROMPT,
)


def _hash_vector(text: str, dim: int) -> list[float]:
    """A deterministic pseudo-random vector for `text`: identical text yields an
    identical vector (so a query equal to a document is distance 0), different text
    diverges. No semantic meaning — enough to exercise the vec0 search path offline."""
    out: list[float] = []
    counter = 0
    while len(out) < dim:
        digest = hashlib.blake2b(f"{text}:{counter}".encode(), digest_size=64).digest()
        for i in range(0, len(digest), 4):
            if len(out) >= dim:
                break
            out.append(int.from_bytes(digest[i : i + 4], "big") / 0xFFFFFFFF * 2 - 1)
        counter += 1
    return out


class StubProvider(AIProvider):
    """Deterministic, offline provider for tests and local development: no network
    and no API key. It routes by prompt prefix and returns a single synthetic
    recipe whose name varies with the prompt, so distinct chapters/blocks don't
    collapse to one under title deduplication."""

    name = "STUB"
    requires_api_key = False
    models: ClassVar[dict[ModelRole, str]] = {
        ModelRole.IMAGE_MATCH: "stub-vision",
        ModelRole.OCR: "stub-vision",
        ModelRole.MANY_RECIPES_PER_FILE: "stub-extract",
        ModelRole.ONE_RECIPE_PER_FILE: "stub-extract",
        ModelRole.BLOCKS_OF_FILES: "stub-extract",
        ModelRole.BOOK_KEYWORDS: "stub-keywords",
        ModelRole.KEYWORD_CLASSIFICATION: "stub-keyword-classification",
        ModelRole.KEYWORD_DEDUP: "stub-dedup",
        ModelRole.INGREDIENT_DEDUP: "stub-ingredient-dedup",
        ModelRole.ASSISTANT: "stub-assistant",
        ModelRole.RECIPE_ENRICHMENT: "stub-enrichment",
        ModelRole.RECIPE_INGREDIENTS: "stub-ingredients",
        ModelRole.RECIPE_INGREDIENTS_FALLBACK: "stub-ingredients-fallback",
        ModelRole.RECIPE_SEMANTICS: "stub-semantics",
    }
    # Matches the production (Gemini) width so stub vectors share the vec0 table.
    embedding_dimensions: ClassVar[int] = 3072
    vision_model: ClassVar[str] = "stub-vision"

    def _complete(
        self,
        prompt: str,
        model: str,
        *,
        schema: dict | None = None,
        temp: float = 0,
        system: str | None = None,
        max_output_tokens: int | None = None,
    ) -> tuple[str, Usage]:
        del max_output_tokens
        usage = Usage(cost_usd=Decimal("0"), input_tokens=0, output_tokens=0)

        if prompt.startswith(IMAGE_MATCH_CHECK_PROMPT[:40]):
            return "yes", usage

        if prompt.startswith(DEDUPLICATE_KEYWORDS_PROMPT[:40]):
            # Echo each keyword as its own canonical form: no merging.
            keywords = json.loads(prompt[prompt.rfind("[") : prompt.rfind("]") + 1])
            return json.dumps({k: k for k in keywords}), usage

        if prompt.startswith(KEYWORD_CLASSIFICATION_PROMPT[:40]):
            candidates = json.loads(prompt[prompt.rfind("[") : prompt.rfind("]") + 1])
            return json.dumps([{"name": name, "category": None} for name in candidates]), usage

        if prompt.startswith(DEDUPLICATE_INGREDIENTS_PROMPT[:40]):
            ingredients = json.loads(prompt[prompt.rfind("[") : prompt.rfind("]") + 1])
            return json.dumps({ingredient: ingredient for ingredient in ingredients}), usage

        if prompt.startswith(BOOK_KEYWORDS_PROMPT[:40]):
            # Deterministic book tags that vary per book, so distinct books get
            # distinct keyword sets offline. A shared term ("Cookbook") plus a
            # per-book token exercises the shared-vocabulary join either way.
            token = hashlib.blake2b(prompt.encode("utf-8"), digest_size=3).hexdigest()
            return json.dumps(["Cookbook", "Stub Cuisine", f"Theme {token}"]), usage

        if prompt.startswith("Recipe ingredient structuring prompt"):
            recipe = json.loads(prompt.rsplit("Recipe ingredient input:\n", 1)[1])
            ingredients = []
            token = recipe["id"].split("-")[0]
            for index, line in enumerate(recipe.get("lines", []), start=1):
                ingredients.append({"id": line["id"], "n": f"Stub Ingredient {token} {index}"})
            return json.dumps({"i": ingredients}), usage

        if (system and system.startswith("Recipe facets prompt")) or prompt.startswith(
            "Recipe facets prompt"
        ):
            recipe_text = (
                prompt.rsplit("Recipe context:\n", 1)[1]
                if "Recipe context:\n" in prompt
                else prompt
            )
            try:
                recipe = json.loads(recipe_text)
            except json.JSONDecodeError:
                recipe, _ = json.JSONDecoder().raw_decode(recipe_text)
            ingredients = recipe.get("ingredients", [])
            key_ingredients = [ingredients[0]] if ingredients else []
            return json.dumps(
                {
                    "k": key_ingredients,
                    "c": [],
                    "m": [],
                    "o": [],
                    "w": ["Cosy", "Fresh", "Outdoor", "Summer", "Weeknight"],
                    "a": None,
                    "s": None,
                }
            ), usage

        if prompt.startswith("Recipe enrichment prompt"):
            recipe = json.loads(prompt.rsplit("Recipe-specific input:\n", 1)[1])
            ingredients = []
            token = recipe["id"].split("-")[0]
            lines = recipe.get("lines", [])
            for index, line in enumerate(lines, start=1):
                ingredients.append(
                    {"id": line["id"], "n": f"Stub Ingredient {token} {index}", "k": index == 1}
                )
            return json.dumps(
                {
                    "i": ingredients,
                    "w": ["Cosy", "Fresh", "Outdoor", "Summer", "Weeknight"],
                }
            ), usage

        suffix = hashlib.blake2b(prompt.encode("utf-8"), digest_size=4).hexdigest()
        # Quote the content, because extraction rejects recipes that are not in their source.
        content = prompt.rsplit("Cookbook Content:\n", 1)[-1].split("\n\nReturn ONLY", 1)[0]
        words = source_words(content)[:40]
        recipe = {
            "name": f"Stub Recipe {suffix}",
            "description": "Synthetic recipe produced by StubProvider for offline dev.",
            "recipeIngredients": [{"text": " ".join(words[:10]) or "stub"}],
            "recipeInstructions": [" ".join(words) or "stub"],
            "recipeYield": "Serves 4",
            "keywords": ["Stub", "Dev"],
        }
        return json.dumps([recipe]), usage

    def embed(self, text: str, task: EmbedTask) -> list[float]:
        return _hash_vector(text, self.embedding_dimensions)

    def read_page(
        self, image: bytes, media_type: str, model: str | None = None
    ) -> tuple[str, Usage]:
        token = hashlib.blake2b(image, digest_size=4).hexdigest()
        text = f"Stub cookbook page {token}. Mix flour, sugar and butter, then bake until golden."
        return text, Usage(cost_usd=Decimal("0"), input_tokens=0, output_tokens=0)

    def embed_batch(self, texts: list[str], task: EmbedTask) -> list[list[float]]:
        return [_hash_vector(text, self.embedding_dimensions) for text in texts]
