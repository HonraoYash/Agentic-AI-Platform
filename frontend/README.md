# FlowRAG — Frontend

React + TypeScript frontend for **FlowRAG** (Agentic AI Platform): chat, agents, tools, recipes, and admin.

## Features

- Chat with agent selection and conversation history
- Create agents and tools
- Recipe builder (knowledge-base pipelines)
- Platform admin (where enabled)
- Responsive layout and shared design tokens (`src/styles/platform-palette.css`)

## Getting Started

### Prerequisites

- Node.js 18+ and npm

### Installation

```bash
# Install dependencies
npm install

# Start development server
npm run dev
```

The app will be available at `http://localhost:5173`

### Build for Production

```bash
npm run build
```

## Project Structure

```
src/
├── components/     # React components (Chat, RecipeBuilder, Sidebar, …)
├── pages/          # Auth and other routed pages
├── context/        # Auth and app context
├── services/       # API clients and local storage helpers
├── styles/         # Global + platform color palette
├── App.tsx         # Shell and tab routing
├── main.tsx        # Entry point
└── index.css       # Tailwind + imports
```

## Environment Variables

Create a `.env` file in the frontend directory:

```
VITE_API_BASE_URL=http://localhost:8000/api/v1
```

Adjust the URL to match your backend.
