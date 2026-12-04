# Coding standards
- Package manager: npm. TypeScript strict mode. React function components + hooks.
- Game rules are pure functions in `app/src/game/`; UI in `app/src/components/`; deck JSON in `app/src/decks/`.
- Tests live next to code as `*.test.ts(x)` and run with Vitest. Every rule gets a test.
- No external audio files; use the Web Audio API.
- Do not edit anything outside `app/` and `game-spec/<slug>/` (design/, progress/) during the game build.
