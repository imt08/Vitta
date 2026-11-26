# Vitta frontend

Next.js App Router UI for the local finance companion.

## Run locally

Start the backend on port 8000, then:

```powershell
cd D:\learning\finance_ai\frontend
npm install
npm run dev
```

Open `http://localhost:3000`. The frontend uses the seeded `dev|local` development user through
the backend's local-auth path. Set `NEXT_PUBLIC_API_URL` in `.env.local` if the API runs elsewhere.

The chat page resumes the most recent conversation, supports idempotent turns and keyboard submit,
and shows the latest structured agent decision trace in the inspector drawer.
