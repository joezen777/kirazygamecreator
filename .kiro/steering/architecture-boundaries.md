# Architecture boundaries
- `app/` is a static SPA (no backend, no network calls at runtime).
- Deck is swappable by replacing one JSON file; nothing else may hardcode categories.
- Drag-and-drop (@dnd-kit/core) and tap-to-move share the same `tryMove(state, from, to)` rule function.
