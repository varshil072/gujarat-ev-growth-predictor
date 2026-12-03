import os
import streamlit as st
import pandas as pd
import plotly.express as px
from database import (
    get_backend_name,
    get_records,
    save_records,
    add_record,
    update_record,
    delete_record,
)
from model import (
    prepare_monthly_series,
    forecast_ev_registrations,
    annual_summary,
    estimate_infrastructure_impact,
)

st.set_page_config(page_title="Gujarat EV Growth Predictor", page_icon="⚡", layout="wide")


def _get_admin_password():
    try:
        if "ADMIN_PASSWORD" in st.secrets:
            return str(st.secrets["ADMIN_PASSWORD"]), True
    except Exception:
        pass
    env_pw = os.environ.get("ADMIN_PASSWORD")
    if env_pw:
        return env_pw, True
    return "admin123", False


admin_password, is_custom_pw = _get_admin_password()
if "is_admin" not in st.session_state:
    st.session_state.is_admin = False

# --- Sidebar ---
with st.sidebar:
    st.header("⚡ Forecast Controls")
    horizon = st.slider("Forecast horizon (years)", 1, 5, 3)
    scenario_pct = st.slider(
        "Policy / Market Scenario (%)",
        min_value=-30,
        max_value=50,
        value=0,
        step=5,
        help="Simulate subsidy changes, fuel price spikes, or accelerated EV adoption.",
    )

    st.divider()
    st.subheader("Storage Backend")
    backend = get_backend_name()
    if backend == "Cloud PostgreSQL":
        st.success(f"Connected: {backend}")
    else:
        st.info(f"Running on: {backend}")
        st.caption("Configure DATABASE_URL in secrets for permanent cloud persistence.")

    st.divider()
    st.subheader("🔐 Admin Access")
    if not st.session_state.is_admin:
        pw_input = st.text_input("Admin password", type="password", placeholder="Enter password to edit data")
        if st.button("Unlock Data Management", use_container_width=True):
            if pw_input == admin_password:
                st.session_state.is_admin = True
                st.rerun()
            else:
                st.error("Incorrect password.")
        if not is_custom_pw:
            st.caption("Local default password: `admin123`. Set `ADMIN_PASSWORD` in secrets before deploying.")
    else:
        st.success("Admin mode unlocked")
        if st.button("Lock Admin Mode", use_container_width=True):
            st.session_state.is_admin = False
            st.rerun()

# --- Header ---
st.title("⚡ Gujarat EV Registration Growth Predictor")
st.caption("Production-ready forecasting, policy scenario analysis, and grid/charging infrastructure planner")

records = get_records()

tab_forecast, tab_impact, tab_admin = st.tabs(
    ["📈 Forecast Dashboard", "🔌 Charging & Grid Impact", "🛠️ Admin Data Management"]
)

# ==============================================================================
# TAB 1: FORECAST DASHBOARD (Public Read-Only)
# ==============================================================================
with tab_forecast:
    if records.empty:
        st.info(
            "No registration data found in the database yet. "
            "Unlock **Admin Access** in the sidebar and upload a CSV (or the included sample template) in the Admin tab."
        )
    else:
        categories = sorted(records["vehicle_category"].dropna().unique().tolist())
        selected_category = st.selectbox("Select Vehicle Category", ["All categories combined"] + categories)

        if selected_category == "All categories combined":
            model_records = records
            if "All categories" in categories and len(categories) > 1:
                model_records = records[records["vehicle_category"] == "All categories"]
        else:
            model_records = records[records["vehicle_category"] == selected_category]

        model_input = model_records.rename(columns={"month": "date"})[["date", "registrations"]]
        try:
            monthly = prepare_monthly_series(model_input)
        except Exception as exc:
            st.error(f"Unable to prepare data for forecasting: {exc}")
            st.stop()

        if len(monthly) < 18:
            st.warning("At least 18 months of data is recommended. Forecasts from shorter histories may be less reliable.")

        forecast, metrics, model_name = forecast_ev_registrations(
            monthly, horizon_years=horizon, scenario_pct=scenario_pct
        )
        annual = annual_summary(monthly, forecast)

        next_12 = float(forecast["predicted"].iloc[:12].sum())
        trailing_12 = float(monthly["registrations"].iloc[-12:].sum())
        growth = ((next_12 - trailing_12) / trailing_12 * 100) if trailing_12 else None
        forecast_start = forecast.index[0].strftime("%b %Y")
        forecast_end = forecast.index[min(11, len(forecast) - 1)].strftime("%b %Y")

        a, b, c, d = st.columns(4)
        a.metric("Saved monthly records", f"{len(model_records):,}")
        b.metric("Next 12 months forecast", f"{next_12:,.0f}", delta=f"{scenario_pct:+}% scenario" if scenario_pct != 0 else None)
        c.metric("Growth vs trailing 12m", f"{growth:.1f}%" if growth is not None else "—")
        d.metric("Model", "Holt-Winters" if "Holt" in model_name else "Linear Fallback")
        st.caption(f"Forecast window: {forecast_start} to {forecast_end} | Category: {selected_category}")

        hist = monthly.reset_index()
        hist["Series"] = "Actual"
        fc = forecast.reset_index().rename(columns={"predicted": "registrations"})
        fc["Series"] = "Scenario Forecast" if scenario_pct != 0 else "Forecast"

        chart_frames = [
            hist[["date", "registrations", "Series"]],
            fc[["date", "registrations", "Series"]],
        ]
        if scenario_pct != 0:
            base_fc = forecast.reset_index().rename(columns={"baseline_predicted": "registrations"})
            base_fc["Series"] = "Baseline Forecast"
            chart_frames.append(base_fc[["date", "registrations", "Series"]])

        chart_data = pd.concat(chart_frames, ignore_index=True)
        fig = px.line(
            chart_data,
            x="date",
            y="registrations",
            color="Series",
            title=f"Monthly Actual vs Predicted EV Registrations ({selected_category})",
        )
        st.plotly_chart(fig, use_container_width=True)

        st.subheader("Annual Summary")
        st.dataframe(
            annual.style.format(
                {
                    "registrations": "{:,.0f}",
                    "predicted_registrations": "{:,.0f}",
                    "growth_percent": "{:.1f}%",
                },
                na_rep="—",
            ),
            use_container_width=True,
        )

        annual_chart = annual.reset_index()
        fig2 = px.bar(
            annual_chart,
            x="year",
            y=["registrations", "predicted_registrations"],
            barmode="group",
            title="Annual Actual and Forecast EV Registrations",
        )
        st.plotly_chart(fig2, use_container_width=True)

        col_val, col_dl = st.columns([2, 1])
        with col_val:
            st.subheader("Model Validation")
            st.write(f"Method: **{model_name}**")
            if metrics:
                st.write(f"12-Month Holdout MAE: **{metrics['MAE']:,.1f} registrations/month**")
                st.write(f"12-Month Holdout RMSE: **{metrics['RMSE']:,.1f} registrations/month**")
            else:
                st.info("Provide at least 30 monthly records to enable 12-month holdout validation (MAE/RMSE).")

        with col_dl:
            st.subheader("Export Reports")
            st.download_button(
                "Download Monthly Forecast CSV",
                forecast.reset_index().to_csv(index=False),
                "gujarat_ev_monthly_forecast.csv",
                "text/csv",
                use_container_width=True,
            )
            st.download_button(
                "Download Annual Summary CSV",
                annual.reset_index().to_csv(index=False),
                "gujarat_ev_annual_summary.csv",
                "text/csv",
                use_container_width=True,
            )

# ==============================================================================
# TAB 2: REAL-WORLD CHARGING & GRID IMPACT ESTIMATOR
# ==============================================================================
with tab_impact:
    st.subheader("Charging Infrastructure & Power Grid Load Estimator")
    st.caption(
        "Translates predicted EV registrations into public charger requirements and added peak electrical load "
        "for utilities (DISCOMs), charging point operators (CPOs), and urban planners."
    )

    if records.empty:
        st.info("Upload data in the Admin tab to generate infrastructure impact estimates.")
    else:
        col_p1, col_p2, col_p3 = st.columns(3)
        evs_per_charger = col_p1.number_input(
            "EVs per public charging point",
            min_value=5,
            max_value=100,
            value=30,
            step=5,
            help="Typical planning benchmark: 20-40 EVs per public charger.",
        )
        avg_charger_kw = col_p2.number_input(
            "Average charging power per EV (kW)",
            min_value=1.0,
            max_value=50.0,
            value=4.5,
            step=0.5,
            help="Blended fleet average (~3 kW for 2W/3W, ~7-11 kW for 4W).",
        )
        coincidence_factor = col_p3.slider(
            "Peak coincidence factor",
            min_value=0.05,
            max_value=0.80,
            value=0.25,
            step=0.05,
            help="Fraction of newly added EVs charging simultaneously during peak grid hours.",
        )

        impact_df = estimate_infrastructure_impact(
            annual,
            evs_per_charger=evs_per_charger,
            avg_charger_kw=avg_charger_kw,
            coincidence_factor=coincidence_factor,
        )

        if impact_df.empty:
            st.warning("No forecast years available to calculate impact.")
        else:
            total_new_evs = int(impact_df["new_evs_predicted"].sum())
            total_chargers = int(impact_df["new_public_chargers_needed"].sum())
            total_peak_mw = float(impact_df["added_peak_load_mw"].sum())

            m1, m2, m3 = st.columns(3)
            m1.metric(f"Total Predicted EVs ({horizon} yrs)", f"{total_new_evs:,}")
            m2.metric("New Public Chargers Needed", f"{total_chargers:,}")
            m3.metric("Cumulative Added Peak Load", f"{total_peak_mw:,.2f} MW")

            st.dataframe(
                impact_df.rename(
                    columns={
                        "new_evs_predicted": "Predicted New EVs",
                        "new_public_chargers_needed": "New Public Chargers",
                        "added_peak_load_mw": "Annual Added Peak Load (MW)",
                        "cumulative_added_load_mw": "Cumulative Peak Load (MW)",
                    }
                ),
                use_container_width=True,
            )

            fig_impact = px.bar(
                impact_df.reset_index(),
                x="year",
                y="added_peak_load_mw",
                title="Estimated Annual Added Peak Electrical Grid Load (MW)",
                labels={"year": "Year", "added_peak_load_mw": "Added Peak Load (MW)"},
            )
            st.plotly_chart(fig_impact, use_container_width=True)

            st.download_button(
                "Download Infrastructure Impact CSV",
                impact_df.reset_index().to_csv(index=False),
                "gujarat_ev_infrastructure_impact.csv",
                "text/csv",
            )

# ==============================================================================
# TAB 3: ADMIN DATA MANAGEMENT (Protected)
# ==============================================================================
with tab_admin:
    if not st.session_state.is_admin:
        st.warning("🔒 This section is locked to prevent unauthorized edits on public deployments.")
        st.info("Enter the Admin Password in the left sidebar to add, upload, edit, or delete registration records.")
    else:
        st.subheader("1. Add or Upload Registration Data")
        with st.expander("Add one monthly record", expanded=False):
            with st.form("add_record_form"):
                col1, col2, col3 = st.columns(3)
                month_value = col1.date_input("Registration month")
                registrations_value = col2.number_input("New registrations", min_value=0, step=1)
                category_value = col3.selectbox(
                    "Vehicle category",
                    ["All categories", "Two Wheeler", "Three Wheeler", "Four Wheeler", "Other"],
                )
                submitted = st.form_submit_button("Save record")
                if submitted:
                    add_record(month_value, registrations_value, category_value)
                    st.success("Record saved to the database.")
                    st.rerun()

        uploaded = st.file_uploader("Upload CSV file to add/update records (VAHAN format)", type=["csv"])
        if uploaded is not None:
            try:
                incoming = pd.read_csv(uploaded)
                count = save_records(incoming, source=f"Upload: {uploaded.name}")
                st.success(f"Saved {count} monthly record(s). Matching month/category records were updated.")
                st.rerun()
            except Exception as exc:
                st.error(f"Upload failed: {exc}")

        st.subheader("2. View and Edit Saved Data")
        if records.empty:
            st.info("No saved data yet. Add a record or upload a CSV above.")
        else:
            display = records.copy()
            display["month"] = pd.to_datetime(display["month"]).dt.date
            edited = st.data_editor(
                display,
                hide_index=True,
                use_container_width=True,
                num_rows="fixed",
                disabled=["id", "source", "updated_at"],
                column_config={
                    "id": st.column_config.NumberColumn("ID"),
                    "month": st.column_config.DateColumn("Month"),
                    "registrations": st.column_config.NumberColumn("Registrations", min_value=0, step=1),
                    "vehicle_category": st.column_config.SelectboxColumn(
                        "Vehicle category",
                        options=["All categories", "Two Wheeler", "Three Wheeler", "Four Wheeler", "Other"],
                    ),
                    "source": st.column_config.TextColumn("Source"),
                    "updated_at": st.column_config.TextColumn("Last updated"),
                },
                key="registration_editor",
            )

            col_save, col_delete = st.columns(2)
            if col_save.button("Save table changes", type="primary"):
                try:
                    if set(records["id"].tolist()) != set(edited["id"].tolist()):
                        st.error("Do not change record IDs in the table.")
                    else:
                        for _, row in edited.iterrows():
                            update_record(row["id"], row["month"], row["registrations"], row["vehicle_category"])
                        st.success("Changes saved permanently.")
                        st.rerun()
                except Exception as exc:
                    st.error(f"Could not save changes: {exc}")

            delete_ids = st.multiselect("Select record IDs to delete", options=records["id"].tolist())
            if col_delete.button("Delete selected records"):
                for record_id in delete_ids:
                    delete_record(record_id)
                st.success(f"Deleted {len(delete_ids)} record(s).")
                st.rerun()

            st.download_button(
                "Download Full Database Backup (CSV)",
                records.to_csv(index=False),
                file_name="gujarat_ev_database_backup.csv",
                mime="text/csv",
            )
