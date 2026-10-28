# The chat page

The frontend is three static files served by FastAPI under `/static`: `index.html`, `styles.css` and `app.js`. It uses
no framework and has no build step, so you can read or change it directly.

## Reading the stream

The page sends `POST /api/chat` with `{query, session_id}` and gets back Server-Sent Events. The browser's
`EventSource` only supports GET, so the page reads the response with `fetch()` and a `ReadableStream` instead.

| Event | What the page does with it |
|---|---|
| `token` | Adds text to the answer |
| `trace` | Adds a row to the trace panel and updates the routing card |
| `citation` | Adds an entry to the citations panel |
| `error` | Shows a failed step, or a failed request |
| `done` | Replaces the streamed text with the final answer and shows time, model calls and cost |

A model sometimes writes a sentence and then decides to call a tool. When that happens the server sends a `retract`
trace event, and the page removes the sentence from the answer.

## What you see

The routing card above each answer lists the agents in the plan and the model used for each step. Hover over a model
to see why the router picked it. While tools run, a progress line says what is happening ("Searching the papers...").

The trace panel has one row per event, with a colored badge for its type. Rows expand to the full JSON, so you can
check a tool's arguments or a call's token count.

Citations in the answer are links. Clicking one scrolls to its entry in the citations panel, which shows the section,
the page, a link to arXiv, and the retrieved passage if the citation came from a search. If a model puts several
citations in one bracket, each gets its own link. A citation to something that was never retrieved gets a warning.

## Controls

Submit is disabled while an answer is streaming. Stop closes the connection, which also cancels the work on the
server. Reset deletes the conversation and starts a new session. Reloading the page restores the conversation from
`/api/history`, and a question that was stopped before it finished is shown as unanswered.

## Safety

Text from models and web pages is HTML-escaped before the small Markdown renderer runs, and only `http` and `https`
addresses become links.
