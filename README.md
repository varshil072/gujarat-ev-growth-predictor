# Gujarat EV Registration Growth Predictor — Production Edition

A deployable Streamlit dashboard for forecasting Gujarat's Electric Vehicle (EV) registration growth, simulating policy scenarios, and estimating charging infrastructure & electrical grid load requirements.

## What's New in This Real-World Version
- **Cloud + Local Hybrid Database (`database.py`)**: Uses PostgreSQL (Supabase/Neon) when `DATABASE_URL` is configured, and automatically falls back to local SQLite (`data/ev_registrations.db`) for offline/local use.
- **Role-Based Admin Access (`app.py`)**: Public visitors get a read-only dashboard; data upload, editing, and deletion are locked behind an Admin password.
- **Policy "What-If" Scenario Slider**: Simulate `-30%` to `+50%` shifts in EV adoption against the Holt-Winters baseline.
- **Charging & Grid Load Estimator (`model.py` + `app.py`)**: Converts predicted EV growth into required public charging stations and added peak grid load (MW).

---

## 1. Run Locally (Windows / VS Code)
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```
- Default local admin password: `admin123`
- Upload `sample_gujarat_ev_template.csv` in the **Admin Data Management** tab to test all charts and 12-month validation immediately.

---

## 2. Load Real Gujarat VAHAN Data
1. Visit the official Parivahan VAHAN Public Dashboard:
   - https://www.analytics.parivahan.gov.in/analytics/publicdashboard/vahan
2. Filter by **State: Gujarat** and **Fuel: ELECTRIC(BOV)** (exclude hybrids).
3. Prepare a CSV with columns: `date` (YYYY-MM-DD), `registrations` (monthly new registrations, not cumulative), and `vehicle_category` (`Two Wheeler`, `Three Wheeler`, `Four Wheeler`, `Other`).
4. Log in as Admin and upload the CSV. Matching month + category entries will update automatically without duplicates.

---

## 3. Deploy Free Online (Streamlit Community Cloud + Supabase/Neon)
Because Streamlit Community Cloud resets local files on reboot, connect a free PostgreSQL database:
1. Create a free PostgreSQL database on **Supabase** (supabase.com) or **Neon** (neon.tech) and copy its connection URI (`postgresql://...`).
2. Push this project folder to a GitHub repository.
3. Go to **share.streamlit.io**, connect your GitHub repo, and select `app.py`.
4. In Streamlit Cloud **App Settings -> Secrets**, paste:
   ```toml
   ADMIN_PASSWORD = "your-strong-password"
   DATABASE_URL = "postgresql://user:password@host:5432/postgres"
   ```
5. Deploy! Your dashboard is now live with permanent cloud storage and protected admin controls.
