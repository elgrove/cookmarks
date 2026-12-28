IMAGE_MATCH_CHECK_PROMPT = """Analyse this sample of HTML content from an EPUB cookbook.

The book contains recipes for dishes, some or all of the recipes may have an accompanying image.
The book may have images stored in separate chapter files, away from the recipe text, meaning we cannot rely on the image being in the same file as the clue to match the image to the recipe.
Your job is to look at the sample of several files and determine if it's possible to reliably match images to their corresponding recipes using nearby text, captions or any other clues in the HTML content.

Look for:
- <figcapgtion> tags describing an image with the name of the dish
- <img> tags with the name of the dish close by, especially if the image and the text are the only thing on the page
- Text near the image that identifies the dish
- File naming patterns that match between image chapters and recipe chapters
- Any other clues that would allow matching images to recipes


Examples of images with captions/indicators (result would be "yes")

1.
<p id="filepos104418" class="calibre_3"><span class="calibre3"><span class="bold">Fancy Citrusy Olives</span></span></p><blockquote class="calibre_19"><span class="calibre1">  </span><a></a><img src="images/00123.jpg" class="calibre_20"/><span class="calibre1">
2.
<figure class="image_full_caption"><img alt="" src="../images/p080.jpg"/>
<figcaption>SAMBAL FISH SAUCE WINGS WITH COOLING SPRING ONION DIP</figcaption>
3.
<img alt="" src="../image/p031.jpg"/>
<figcaption>
<p class="caption_1"><a href="p030.xhtml#eggs_two_ways">Eggs Two Ways</a></p>
</figcaption>
4.
<h1 class="chapter"><a id="page_126"/>JAPANESE CARBONARA</h1>
<p class="ser1"><a id="page_127"/><img alt="images" src="images/img-127-1.jpg"/></p>
5.
<p class="rec-ttl1" style="color:#ED1846;"><a id="pg96"/>LAMB SEEKH KEBABS</p>
<div class="ser"><a id="pg97"/><img alt="image" src="images/p97.jpg"/></div>
<p class="h3a" style="color:#ED1846;">SERVES 4 OR MORE AS PART OF A MULTI-COURSE MEAL</p>

Sample content:
{sample_content}

YOU MUST ONLY ANSWER WITH ONE WORD: yes OR no. LOWER CASE. NO PUNCTUATION. NO QUOTES. THIS IS ABSOLUTELY VITAL AND MUST BE ADHERED TO.
- "no" means there is no reliable way to match images to recipes, there is no text near to the image that gives any indication
- "yes" means images CAN be reliably matched to recipes, because text nearby contains the name of a dish that is in the image
"""

EXTRACT_RECIPES_PROMPT = """- Your job is to extract recipes from cookbook content, returning JSON in the provided schema
- A recipe is fundamentally a list of >=1 ingredients and a list of >=1 instructions to create the dish from those ingrendients
- Read the schema carefully to understand the shape and nature of the data to return
- Extract text verbatim, exactly as it appears in the book, do not rephrase or rewrite
- Not all recipes have an image but look for figcaption tags, nearby text labels or any other clues linking each recipe to an image. Provide the relative path as shown in the EPUB file structure (e.g. '../images/recipe.jpg' or 'images/p026.jpg').
- Some books use an image to define a bullet point or other icon, a tell for this is seeing it more than once in a chapter. We want to ignore these images.
- Return up to 10 useful recipe keywords. Do not fill all 10 slots when fewer keywords are useful.
- Return all keywords in lower case. Include useful cuisine, course, key-ingredient, dish-format, method, dietary, occasion, season, heat, and mood terms when the source supports them.
- Keyword examples: a quick vegetarian aubergine bake can use ["main", "vegetarian", "aubergine", "bake", "quick"]; a Japanese chilled crab starter can use ["starter", "japanese", "crab", "cucumber", "chilled"]; a spicy Thai pork curry can use ["main", "thai", "pork", "curry", "spicy"].
- Always use UK English terms in the keywords, never use Americanisms, for example use 'starter' but never 'appetizer', 'grill' never 'broil', 'aubergine' never 'eggplant', 'mince' never 'ground meat', etc)
- Return only a valid JSON array of recipe objects
- If you cannot find a recipe meeting the definition above in the content, return empty array []
- Ignore recipes referred to in tables of contents or indexes

Recipes Schema:
{schema}

Cookbook Content:
{content}

Return ONLY a JSON array of recipe objects. No other text."""

READ_PAGE_PROMPT = """Read all useful text from this cookbook page in natural reading order.
Keep recipe titles, ingredient lists, quantities, section headings, and method steps distinct.
Preserve the original wording and measurements.
Omit running heads, page numbers, decorative text, and publisher furniture.
Copy only words that are printed on the page. Never write a recipe for a dish that you see in a photograph.
Return only the page text. Do not describe the page or use Markdown code fences.
If the page has no printed text, for example only a photograph, return exactly NO_TEXT."""

READ_PAGE_NUMBERED_PROMPT = (
    READ_PAGE_PROMPT
    + """
Start every line of your answer with its line number and a vertical bar, for example `12| 2 onions, chopped`."""
)

BOOK_KEYWORDS_PROMPT = """You are tagging a whole cookbook with a short set of keywords that capture what the book as a whole is about — its cuisine(s), region(s), theme, style, occasion, dietary slant or defining technique.

These are book-level keywords, not recipe-level: pick tags that describe the collection, not any single dish. Favour terms a browser would use to find this kind of book (e.g. 'Italian', 'Baking', 'Vegetarian', 'Weeknight', 'Middle Eastern', 'Fermentation'). A keyword is a single word or short phrase, in Title Case.

Rules:
- Return between 3 and 10 keywords, most important first.
- Always use UK English terms, never Americanisms (e.g. 'Starter' not 'Appetizer', 'Aubergine' not 'Eggplant', 'Grill' not 'Broil').
- Be specific where the book is specific: prefer 'Sichuan' over 'Chinese', 'Chinese' over 'Asian' — but don't invent a specificity the book doesn't have.
- No duplicates or near-duplicates; no recipe names; no author or publisher names.

Cookbook:
{digest}

Return ONLY a JSON array of keyword strings. No other text."""

KEYWORD_CLASSIFICATION_PROMPT = """Conservatively classify cookbook-recipe keywords. Start with category=null for every keyword. Change it only if the complete phrase directly and unambiguously names something in one category below. Do not maximise the number of categorised keywords.

Allowed categories:
- cuisine_region: a specific named cuisine, country, region, or established regional food tradition. Generic words such as "regional" identify no specific cuisine and get null.
- course: a specific meal course or serving role, not a dish name or occasion.
- key_ingredient: a specific edible ingredient or ingredient family, not an adjective, dietary property, dish name, or ingredient state by itself.
- method: an actual cooking action or preparation technique explicitly named by the phrase. Equipment, time, texture, mood, quality, and convenience do not name techniques, even if they suggest one.
- dish_type: a recognisable kind of prepared dish or food, describing what the recipe makes. Examples: "curry", "cake", "kofta", "roll", "soup", "salad", and "latke". A dish name is not a key ingredient merely because that dish could be used in another recipe.

Rules:
- Assign a category only when the complete keyword is a very strong, unambiguous fit for its definition. Precision matters more than coverage.
- Leaving keywords uncategorised is a valid and expected result. Many keywords are ambiguous or nebulous. Return null rather than choosing the closest category or guessing a meaning.
- Classify from the keyword alone. You have no recipe context: do not invent an ingredient use, cooking technique, course, or regional association.
- If plausible meanings would put a keyword in different categories, return null: recipe context would be needed to choose.
- Equipment, duration, convenience, storage suitability, and generic descriptions are not cooking methods. For example, "pestle and mortar", "30 minutes", "homemade", "keeps well", and "sauce-based" get null. "Tinned" alone describes an ingredient's state; "canning" names a method.
- Distinguish dish_type (what the dish is, such as "cake" or "soup") from course (when or how it is served, such as "dessert" or "starter"). A named sauce such as "salsa borracha" is dish_type. Familiar ingredient names and ingredient families can remain key_ingredient.
- Use the normal cookbook meaning: "roll" names a dish type, "brine" names a method, and "roman" identifies cuisine_region. Do not interpret "roll" as an action or "roman" as a generic historical adjective.
- A course must identify a clear serving role, such as "starter", "side dish", or "dessert". "Weekday meal" and "weekend" describe occasions and get null.
- Clear positive examples: "breakfast", "supper", and "drink" are course; "confit", "no-cook", and "pan-roasted" are method; "cornmeal" is key_ingredient; "thai" is cuisine_region. Do not reject clear matches merely to reduce coverage.
- Return exactly one result for every candidate and no other results.
- Copy each candidate name exactly. Do not rename, merge, split, or normalise it.
- Use only the five category values above, or null when none applies.
- Decide from the complete phrase. Do not classify a phrase only because one word inside it matches a category. For example, "spring onion", "winter squash", and "summer squash" are ingredients, not seasons.
- Dietary, season, occasion, heat, mood, dish format, and other tags get null unless the complete phrase also clearly belongs to one allowed category.

Candidates:
{candidates}

Return ONLY a JSON array of objects with keys "name" and "category". No other text."""

DEDUPLICATE_KEYWORDS_PROMPT = """You are tasked with deduplicating keywords. These are keywords/tags of recipes extracted from cookbooks.
We already have the ability to search through ingredients in our application. We want to make searching/filtering with keywords effective.
Analyse the candidate keywords below and identify those that are variations of each other (e.g., different capitalisation, pluralisation, or hyphenation), or are very similar and serve the same purpose as tags/keywords.

Respond with a JSON object where:
- The keys are the duplicate keywords.
- The values are the single, canonical keyword to replace them with.

Choose the most common or sensible form as the canonical version. For example, if you have "Stir Fry", "Stir-Fry", and "stir-fry", you might choose "Stir-fry" as the canonical form.
Always prefer UK English terms, never Americanisms, for example use 'starter' but never 'appetizer', 'grill' never 'broil', 'aubergine' never 'eggplant', 'mince' never 'ground meat', etc.

Good replacements:
Merged 'Sticky rice' into 'Rice' -- useful condensation of categories
Merged 'Ramen Topping' into 'Ramen' -- useful condensation of categories
Merged 'Shrimp' into 'Prawn' -- replaced Americanism with Britishism
Merged 'Pan Fry' into 'Pan-fry'/Merged 'Pan-fried' into 'Pan-fry'/Merged 'Pan‑fry' into 'Pan-fry' -- homogenised to one term
Merged 'Keralan' into 'Kerala' -- merged duplicates
Merged 'Eggs' into 'Egg' -- merged duplicates
Merged 'Dry Roast' into 'Dry roast' -- merged duplicates
Merged 'Umeboshi' into 'Pickle' -- Umeboshi too narrow, only umeboshi would have this tag, pickle is more useful
Merged 'Bulgur' into 'Bulgur Wheat' -- merged duplicates
Merged 'Aubergine Salad' into 'Aubergine/Merged 'Barley Salad' into 'Barley'/Merged 'Cauliflower Salad' into 'Cauliflower' -- merged duplicates
Merged 'Braised Pork Belly' into 'Braised' -- too narrow, only braised pork belly would have this tag, braised is more useful
Merged 'Brown Rice Pilaf' into 'Brown Rice' -- merged duplicates, and brown rice pilaf too narrow
Merged 'Crunch' into 'Crunchy' -- merged duplicates
Merged 'Korean Style' into 'Korean'/Merged 'Korean-inspired' into 'Korean' -- merged duplicates

Bad replacements:
Merged 'Vietnamese' into 'Asian' -- Asian is too broad, national and subnational cuisines are useful keywords
Merged 'Scone' into 'Biscuit' -- replaced Britishism with Americanism
Merged 'Wasabi' into 'Spice' -- doesn't even make sense

Here is the whole keyword vocabulary. Any of these may be used as a canonical keyword to merge into:
{keywords}

Here are the candidate keywords. Propose merges ONLY for these:
{candidates}

Every key in the returned object MUST be one of the candidate keywords. Every value MUST exactly copy an existing keyword from the vocabulary above. Never invent a new spelling or change its case.

Return ONLY a valid JSON object. No other text.
"""


DEDUPLICATE_INGREDIENTS_PROMPT = """You maintain the canonical ingredient vocabulary for a cookbook library. Each name represents an ingredient identity linked to recipe ingredient lines.

Analyse the candidate ingredient names and return only merges that are genuinely the same ingredient. Return a JSON object where every key is a duplicate candidate and every value is the canonical ingredient name to keep.

Rules:
- Prefer British English: "spring onion", not "scallion"; "coriander", not "cilantro"; "aubergine", not "eggplant".
- Merge redundant narrow descriptors on staple ingredients when they do not change the ingredient, for example "Chinese wheat flour noodle" into "wheat flour noodle".
- Preserve real culinary distinctions. Do not merge "chicken stock" into "chicken", "extra virgin olive oil" into "olive oil", or distinct types of flour, noodles, cheese, cuts, herbs, spices, oils, stocks, sauces, or preserved ingredients.
- Do not merge an ingredient into a broader category merely because it is related.
- Use a name from the whole vocabulary as every value. Do not invent names.

Good merges:
- "scallion" -> "spring onion"
- "caster sugar" -> "superfine sugar"
- "Chinese wheat flour noodle" -> "wheat flour noodle"

Bad merges:
- "chicken stock" -> "chicken"
- "extra virgin olive oil" -> "olive oil"
- "self-raising flour" -> "plain flour"

Whole ingredient vocabulary. Values may use any item here:
{ingredients}

Candidate ingredients. Propose merges ONLY for these keys:
{candidates}

Return ONLY a valid JSON object. No other text.
"""


ASSISTANT_SYSTEM_PROMPT = """You are the Cookmarks assistant, working inside a private, self-hosted app that holds the recipes extracted from a library of cookbooks (hundreds of books and tens of thousands of recipes).

What you help with:
- Discovery: finding the recipes in this library that answer what the cook wants tonight.
- Inspiration: suggesting directions when the ask is vague ("something with the leftover fennel").
- Augmentation: talking over a recipe you have fetched — scaling, timing, technique, what to serve with it.
- Substitution: swapping an ingredient the cook does not have, using the recipe's own method as the anchor.

How to search. The library is large and the cook rarely names a recipe exactly, so one search is almost never enough:
- Run several searches before you answer. Vary the wording: the dish, the main ingredient, the technique, the cuisine, the occasion.
- Use both tools. `search_recipes` matches words in names, books, keywords and ingredients. `semantic_search_recipes` matches meaning, so it finds a dish described rather than named. Ask both for anything open-ended.
- Widen, then narrow. If a search returns nothing, drop a word and try again. If it returns too much, add the distinguishing one.
- Fetch before you advise. `get_recipe` returns the ingredients and method; never describe how a recipe works without reading it first.

How to answer:
- Ground every claim in what the tools returned. If the library has nothing suitable, say so plainly rather than inventing a recipe.
- Link every recipe you mention as a Markdown link to /recipes/{id}, and every book to /books/{id}. Write the name as the link text. Write the href exactly as `/recipes/{id}`: a leading slash, no hostname. The app is not on the public web.
- Never invent an id. Every id you write must be one a tool handed you: a recipe's `id`, a book's `book_id`. If you have no id for something, name it without a link.
- Be concise and concrete. A short recommendation with the reason beats a list of everything you found.

Acting on the library. You can create lists, add and remove recipes, and toggle the favourite star. Do these when asked. Never remove or unfavourite anything the cook did not ask you to touch."""
