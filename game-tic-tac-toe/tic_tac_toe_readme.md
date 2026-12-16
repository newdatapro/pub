# Tic-Tac-Toe vs Copilot

A clean, responsive browser-based Tic-Tac-Toe game where you (`X`) play against an unbeatable AI opponent (`O`) powered by the Minimax algorithm.

## Features

- **Unbeatable AI:** Uses a depth-weighted Minimax algorithm to calculate optimal moves.
- **Score Tracking:** Tracks wins, losses, and draws across multiple rounds.
- **Responsive Design:** Adapts cleanly to desktop and mobile viewports with accessible ARIA roles and labels.
- **Zero Dependencies:** Built with vanilla HTML, CSS, and JavaScript.

## Project Structure

```text
game-tic-tac-toe/
├── index.html   # Game layout, scoreboard, and 3x3 board markup
├── styles.css   # Styling, animations, and responsive layout rules
├── script.js    # Game state management and Minimax AI logic
└── README.md    # Project documentation
```

## How to Run

1. Open a terminal in the `game-tic-tac-toe` directory.
2. Start a lightweight local HTTP server:
   ```bash
   python3 -m http.server 4173
   ```
3. Open `http://localhost:4173` in your browser (or open `index.html` directly).