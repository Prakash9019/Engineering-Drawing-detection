# CDCI recruiter demo UI

Run the API and worker separately using api/README.md.

\`\`\`powershell
cd web
npm install
$env:NEXT_PUBLIC_API_URL = "http://127.0.0.1:8000"
npm run dev
\`\`\`

Open http://localhost:3000. The local API defaults to authentication disabled. The UI deliberately does not embed an API key; use a server-side session/BFF integration before enabling authentication for a deployed UI.
