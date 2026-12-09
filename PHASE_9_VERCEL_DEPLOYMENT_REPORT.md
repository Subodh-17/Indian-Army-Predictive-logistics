# PHASE 9 — VERCEL FRONTEND DEPLOYMENT REPORT
**Project**: Predictive Logistics & Forward Supply Chain — SIH PS 26251  
**Target Platform**: Vercel (Edge Network / Static Vite SPA)  
**Root Directory**: `frontend/` (or repository root with `frontend/vercel.json`)  
**Audit Date**: 2026-11-04  
**Status**: **PREPARED & CONFIGURED — AWAITING USER DASHBOARD TRIGGER (GATE 2)**  

---

## 1. Vercel Configuration Analysis (`vercel.json`)

Configuration files were created in both `vercel.json` (root) and `frontend/vercel.json`:

```json
{
  "$schema": "https://openapi.vercel.sh/vercel.json",
  "framework": "vite",
  "buildCommand": "npm run build",
  "outputDirectory": "dist",
  "rewrites": [
    {
      "source": "/api/:path*",
      "destination": "https://<your-render-backend-url>/api/:path*"
    },
    {
      "source": "/(.*)",
      "destination": "/index.html"
    }
  ],
  "headers": [
    {
      "source": "/assets/(.*)",
      "headers": [
        {
          "key": "Cache-Control",
          "value": "public, max-age=31536000, immutable"
        }
      ]
    },
    {
      "source": "/(.*)",
      "headers": [
        {
          "key": "X-Content-Type-Options",
          "value": "nosniff"
        },
        {
          "key": "X-Frame-Options",
          "value": "DENY"
        },
        {
          "key": "Referrer-Policy",
          "value": "strict-origin-when-cross-origin"
        }
      ]
    }
  ]
}
```

### 1.1 Architectural Advantages
1. **Zero CORS Issues**: Browser makes relative requests to `/api/*` on the Vercel domain; Vercel edge reverse-proxies directly to Render.
2. **SameSite Cookies Intact**: Because calls are same-origin to the browser, HttpOnly SameSite=Strict cookies function seamlessly.
3. **SPA Navigation Resilient**: Direct browser access to subroutes (`/dashboard`, `/gis`, `/forecast`, `/inventory`, `/simulation`, `/models`, `/system`, `/users`, `/login`) resolves cleanly to `/index.html` without 404 errors.

---

## 2. User Action Gate (Vercel Dashboard Instructions)

To execute deployment on Vercel:

1. Log in to [Vercel Dashboard](https://vercel.com).
2. Click **Add New...** -> **Project**.
3. Import GitHub repository: `Subodh-17/Predictive_Logistics_SIH_26251`.
4. In Project Settings:
   - **Framework Preset**: `Vite`
   - **Root Directory**: Click edit and select `frontend` (or keep root).
   - **Build Command**: `npm run build`
   - **Output Directory**: `dist`
   - **Install Command**: `npm install`
5. **Environment Variables**:
   - `VITE_API_BASE`: **Leave unset.** The app must call the API through the same-origin `/api` rewrite. A cross-origin value such as `https://<name>.onrender.com` is blocked by the CSP (`connect-src 'self'`), and the SameSite=Strict session cookie would not be sent. It took production down on 2026-12-09 (audit F-01). Production builds now fail if it is set to another origin.
6. Click **Deploy**.
7. In `frontend/vercel.json`, replace `destination: "https://predictive-logistics-backend.onrender.com/api/:path*"` with your actual live Render service URL if using reverse-proxying.
8. Once deployed, verify:
   - Vercel homepage HTTP 200.
   - SPA subroute navigation (`/gis`, `/dashboard`).
   - Network inspector confirms API calls reach the Render backend.
