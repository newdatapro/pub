# AI & ML Fundamentals Flashcards

A single-file, interactive flashcard study app covering 10 core AI and Machine Learning concepts. Built with HTML, Tailwind CSS (CDN), and vanilla JavaScript—no build step or backend required.

## Features

- **10 Core Questions:** Covers rule-based vs. ML systems, supervised data alignment, feature weights, model training vs. evaluation, neural network architecture, representation learning, generative AI, context injection, agentic tool-calling loops, and systems of record.
- **3D Flip Cards:** Click the card, use the **Flip Card** button, or press `Space`.
- **Navigation & Shuffling:** Step through cards with **Previous / Next** buttons or arrow keys, and randomize order with **Shuffle**.
- **Mastery Tracking:** Mark cards as mastered (`M` key or button); progress persists locally via `localStorage`.
- **Quick-Reference View:** Switch to **View All (10)** to scan all questions, answers, and explanations at once or jump directly into studying any card.

## Quick Start

1. Download or save `ai_ml_flashcards.html` locally.
2. Open it directly in any modern web browser:
   - **macOS:** Double-click the file, or run `open ai_ml_flashcards.html`
   - **Windows:** Double-click the file, or run `start ai_ml_flashcards.html`
   - **Linux:** Run `xdg-open ai_ml_flashcards.html`
3. *(Optional)* Serve via a local static server:
   ```bash
   python3 -m http.server 8000
   ```
   Then visit `http://localhost:8000/ai_ml_flashcards.html`.

## Keyboard Shortcuts

| Key | Action |
| :--- | :--- |
| `Space` | Flip the current card |
| `←` / `→` | Previous / Next card |
| `M` | Toggle **Mastered** status |

## Notes

- Styling uses the Tailwind CSS CDN and Google Fonts (`Inter`), so an internet connection is recommended for the intended typography and layout.
- Mastery progress is stored in your browser under the `localStorage` key `ai_ml_flashcards_mastered_v1` and can be reset from the **View All (10)** screen.
