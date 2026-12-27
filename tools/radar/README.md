# CØSMØS AURA Radar: setup

The page is static, so a free Cloudflare Worker holds the API key. Never put the key in this repo.

1. **Get the key.** Open https://api.lastzradar.com/account, log in with a free Patreon account and copy the key. It is shown once.
2. **Create the Worker.** At https://dash.cloudflare.com (free plan), create a Worker named `cosmos-radar`, replace its code with `worker.js` from this folder and deploy.
3. **Add the key.** In the Worker's settings, under variables and secrets, add a **Secret** named `RADAR_KEY` with the key as its value, and deploy.
4. **Connect the page.** Put the Worker's address (`https://cosmos-radar.….workers.dev`) in `config.js`.

The free key allows 1,000 lookups a day (UTC), shared by everyone who uses the page. State maps need the paid PRO key, so this page doesn't use them.

Data: [Last Z Radar](https://lastzradar.com/), an independent project.
