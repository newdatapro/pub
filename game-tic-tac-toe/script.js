const boardElement = document.getElementById("board");
const cells = [...document.querySelectorAll(".cell")];
const statusElement = document.getElementById("status");
const statusText = document.getElementById("statusText");
const playerScoreElement = document.getElementById("playerScore");
const copilotScoreElement = document.getElementById("copilotScore");
const drawScoreElement = document.getElementById("drawScore");

let board = Array(9).fill("");
let gameOver = false;
let copilotThinking = false;
let scores = { player: 0, copilot: 0, draws: 0 };

const wins = [
  [0, 1, 2], [3, 4, 5], [6, 7, 8],
  [0, 3, 6], [1, 4, 7], [2, 5, 8],
  [0, 4, 8], [2, 4, 6]
];

function getOutcome(state) {
  for (const line of wins) {
    const [a, b, c] = line;
    if (state[a] && state[a] === state[b] && state[a] === state[c]) {
      return { winner: state[a], line };
    }
  }
  return state.includes("") ? null : { winner: "draw", line: [] };
}

function setStatus(text, thinking = false) {
  statusText.textContent = text;
  statusElement.classList.toggle("thinking", thinking);
}

function renderMove(index, mark) {
  board[index] = mark;
  const cell = cells[index];
  cell.textContent = mark;
  cell.classList.add(mark.toLowerCase(), "filled");
  cell.disabled = true;
  cell.setAttribute("aria-label", `${mark === "X" ? "Your" : "Copilot"} mark`);
}

function finishGame(outcome) {
  gameOver = true;
  cells.forEach(cell => cell.disabled = true);

  if (outcome.winner === "draw") {
    scores.draws++;
    setStatus("It's a draw");
  } else if (outcome.winner === "X") {
    scores.player++;
    setStatus("You win!");
  } else {
    scores.copilot++;
    setStatus("Copilot wins");
  }

  outcome.line.forEach(index => cells[index].classList.add("winner"));
  updateScores();
}

function updateScores() {
  playerScoreElement.textContent = scores.player;
  copilotScoreElement.textContent = scores.copilot;
  drawScoreElement.textContent = scores.draws;
}

function minimax(state, isMaximizing, depth) {
  const outcome = getOutcome(state);
  if (outcome) {
    if (outcome.winner === "O") return 10 - depth;
    if (outcome.winner === "X") return depth - 10;
    return 0;
  }

  if (isMaximizing) {
    let best = -Infinity;
    for (let i = 0; i < 9; i++) {
      if (!state[i]) {
        state[i] = "O";
        best = Math.max(best, minimax(state, false, depth + 1));
        state[i] = "";
      }
    }
    return best;
  }

  let best = Infinity;
  for (let i = 0; i < 9; i++) {
    if (!state[i]) {
      state[i] = "X";
      best = Math.min(best, minimax(state, true, depth + 1));
      state[i] = "";
    }
  }
  return best;
}

function chooseCopilotMove() {
  let bestScore = -Infinity;
  let move = null;

  for (let i = 0; i < 9; i++) {
    if (!board[i]) {
      board[i] = "O";
      const score = minimax(board, false, 0);
      board[i] = "";
      if (score > bestScore) {
        bestScore = score;
        move = i;
      }
    }
  }
  return move;
}

function copilotTurn() {
  if (gameOver) return;
  copilotThinking = true;
  setStatus("Copilot is thinking...", true);
  cells.forEach(cell => { if (!cell.classList.contains("filled")) cell.disabled = true; });

  window.setTimeout(() => {
    const move = chooseCopilotMove();
    if (move !== null) renderMove(move, "O");
    copilotThinking = false;

    const outcome = getOutcome(board);
    if (outcome) finishGame(outcome);
    else {
      setStatus("Your turn");
      cells.forEach((cell, index) => { if (!board[index]) cell.disabled = false; });
    }
  }, 550);
}

cells.forEach((cell, index) => {
  cell.addEventListener("click", () => {
    if (gameOver || copilotThinking || board[index]) return;
    renderMove(index, "X");

    const outcome = getOutcome(board);
    if (outcome) finishGame(outcome);
    else copilotTurn();
  });
});

function resetRound() {
  board = Array(9).fill("");
  gameOver = false;
  copilotThinking = false;
  cells.forEach((cell, index) => {
    cell.textContent = "";
    cell.disabled = false;
    cell.className = "cell";
    cell.setAttribute("aria-label", ["Top left","Top center","Top right","Middle left","Middle center","Middle right","Bottom left","Bottom center","Bottom right"][index]);
  });
  setStatus("Your turn");
}

document.getElementById("newRoundButton").addEventListener("click", resetRound);
document.getElementById("resetButton").addEventListener("click", () => {
  scores = { player: 0, copilot: 0, draws: 0 };
  updateScores();
  resetRound();
});
