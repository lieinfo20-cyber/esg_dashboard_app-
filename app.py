import os
import time
import yaml
import pandas as pd
import streamlit as st
import plotly.express as px
import plotly.graph_objects as go

with open('config.yaml', 'r') as f:
    CFG = yaml.safe_load(f)

APP_TITLE = CFG['app'].get('title', 'ESG Live Dashboard')
REFRESH_SECS = CFG['app'].get('refresh_seconds', 120)
INTENSITY_LABEL = CFG['app'].get('intensity_denominator_label', 'Output')

@st.cache_data(ttl=REFRESH_SECS)
def load_csv(path: str) -> pd.DataFrame:
    if not os.path.exists(path):
        return pd.DataFrame()
    df = pd.read_csv(path)
    if 'date' in df.columns:
        df['date'] = pd.to_datetime(df['date'], errors='coerce')
    return df

@st.cache_data(ttl=REFRESH_SECS)
def load_data() -> dict:
    base = CFG['sources']['base_path']
    files = CFG['sources']['files']
    return {k: load_csv(os.path.join(base, v)) for k, v in files.items()}

def dq_summary(df: pd.DataFrame, name: str) -> str:
    if df.empty:
        return f"{name}: no rows found"
    missing = df.isna().mean().round(2)
    warn_cols = missing[missing > 0].index.tolist()
    return f"{name}: {len(df)} rows; missing → {', '.join(warn_cols) if warn_cols else 'none'}"

@st.cache_data(ttl=REFRESH_SECS)
def get_filter_values(data: dict) -> dict:
    sites = data.get('sites', pd.DataFrame())
    bu, site_ids, regions, dates, scopes = [], [], [], [], []
    for key in ['emissions', 'energy', 'water', 'waste', 'safety', 'workforce', 'governance']:
        df = data.get(key, pd.DataFrame())
        if not df.empty:
            bu.extend(df.get('business_unit', pd.Series(dtype=str)).dropna().unique().tolist())
            site_ids.extend(df.get('site_id', pd.Series(dtype=str)).dropna().unique().tolist())
            dates.extend(df.get('date', pd.Series(dtype='datetime64[ns]')).dropna().tolist())
            if key == 'emissions' and 'scope' in df.columns:
                scopes.extend(df['scope'].dropna().unique().tolist())
    if not sites.empty:
        regions = sites.get('region', pd.Series(dtype=str)).dropna().unique().tolist()
    return {
        'business_units': sorted(set(bu)),
        'site_ids': sorted(set(site_ids)),
        'regions': sorted(set(regions)),
        'dates': sorted(set(dates)),
        'scopes': sorted(set(scopes)),
    }

def apply_filters(df: pd.DataFrame, bu, site, region, date_range, data: dict) -> pd.DataFrame:
    if df.empty:
        return df
    if bu and 'business_unit' in df.columns:
        df = df[df['business_unit'].isin(bu)]
    if site and 'site_id' in df.columns:
        df = df[df['site_id'].isin(site)]
    if region and 'site_id' in df.columns:
        sites = data.get('sites', pd.DataFrame())
        if not sites.empty and 'region' in sites.columns:
            df = df.merge(sites[['site_id', 'region']], on='site_id', how='left')
            df = df[df['region'].isin(region)]
    if date_range and 'date' in df.columns:
        start, end = date_range
        df = df[(df['date'] >= start) & (df['date'] <= end)]
    return df

def kpi(label: str, value, help_text=None):
    st.metric(label, value if value is not None else '--', help=help_text)

st.set_page_config(page_title=APP_TITLE, layout='wide')
st.title(APP_TITLE)

if REFRESH_SECS and REFRESH_SECS > 0:
    st.experimental_set_query_params(_=int(time.time()))
    st.caption(f"Auto-refresh every {REFRESH_SECS} seconds")

data = load_data()
filters = get_filter_values(data)
with st.sidebar:
    st.header("Filters")
    bu_sel = st.multiselect("Business unit", options=filters['business_units'])
    site_sel = st.multiselect("Site", options=filters['site_ids'])
    region_sel = st.multiselect("Region", options=filters['regions'])
    if filters['dates']:
        start, end = min(filters['dates']), max(filters['dates'])
        date_sel = st.slider("Date range", min_value=start, max_value=end, value=(start, end))
    else:
        date_sel = None
    scope_sel = st.multiselect("Scope (GHG)", options=filters['scopes'])

    st.divider()
    st.subheader("Data quality")
    for name in ['emissions', 'energy', 'water', 'waste', 'safety', 'workforce', 'governance', 'sites', 'electricity_costs']:
        st.caption(dq_summary(data.get(name, pd.DataFrame()), name))

st.subheader("Greenhouse Gas Emissions")
emi = apply_filters(data.get('emissions', pd.DataFrame()), bu_sel, site_sel, region_sel, date_sel, data)
if scope_sel and 'scope' in emi.columns:
    emi = emi[emi['scope'].isin(scope_sel)]
if not emi.empty and 'emissions_tco2e' in emi.columns:
    total_ghg = emi['emissions_tco2e'].sum()
    if 'intensity_denominator' in emi.columns:
        denom = emi['intensity_denominator'].replace(0, pd.NA).dropna()
        intensity = (emi['emissions_tco2e'].sum() / denom.sum()) if not denom.empty else None
    else:
        intensity = None
    c1, c2 = st.columns(2)
    with c1: kpi("Total emissions (tCO2e)", f"{total_ghg:,.0f}")
    with c2: kpi(f"Emissions intensity (tCO2e / {INTENSITY_LABEL})", f"{intensity:.3f}" if intensity is not None else None)
    if 'date' in emi.columns:
        st.plotly_chart(px.line(emi.sort_values('date'), x='date', y='emissions_tco2e',
                                color='scope' if 'scope' in emi.columns else None,
                                title='Emissions trend'), use_container_width=True)

st.subheader("Energy")
ene = apply_filters(data.get('energy', pd.DataFrame()), bu_sel, site_sel, region_sel, date_sel, data)
if not ene.empty:
    total_energy = ene.get('energy_mwh', pd.Series(dtype=float)).sum()
    renewable = ene.get('renewable_mwh', pd.Series(dtype=float)).sum()
    pct_ren = (renewable / total_energy * 100) if total_energy and total_energy > 0 else None
    k1, k2, k3 = st.columns(3)
    with k1: kpi("Energy (MWh)", f"{total_energy:,.0f}")
    with k2: kpi("Renewables (MWh)", f"{renewable:,.0f}")
    with k3: kpi("% Renewables", f"{pct_ren:.1f}%" if pct_ren is not None else None)

    if 'date' in ene.columns and {'energy_mwh', 'renewable_mwh'}.issubset(ene.columns):
        st.plotly_chart(px.area(ene.sort_values('date'), x='date', y=['energy_mwh', 'renewable_mwh'],
                                color='site_id', title='Energy & renewables over time'),
                        use_container_width=True)

    target_solar_global = CFG['alerts'].get('solar_target_pct', None)
    if target_solar_global is not None and pct_ren is not None:
        figg = go.Figure(go.Indicator(
            mode="gauge+number",
            value=float(pct_ren),
            gauge={
                "axis": {"range": [0, max(100, target_solar_global * 1.5)]},
                "bar": {"color": "#1A9C2C"},
                "threshold": {"line": {"color": "red", "width": 4}, "thickness": 0.75, "value": float(target_solar_global)}
            },
            title={"text": f"% Renewables vs target ({target_solar_global}%)"}
        ))
        st.plotly_chart(figg, use_container_width=True)

    if 'site_id' in ene.columns and {'energy_mwh', 'renewable_mwh'}.issubset(ene.columns):
        latest = ene.sort_values('date').groupby('site_id').tail(1).copy()
        latest['solar_pct_site'] = (latest['renewable_mwh'] / latest['energy_mwh'] * 100)

        site_targets = CFG.get('solar_targets_by_site', {})
        def get_target(site):
            return site_targets.get(str(site), target_solar_global)
        latest['target_pct'] = latest['site_id'].apply(get_target)

        def color_for(row):
            val = row['solar_pct_site']
            tgt = row['target_pct']
            if pd.isna(val) or pd.isna(tgt):
                return 'gray'
            if val >= tgt:
                return 'green'
            elif val >= (tgt - 10):
                return 'orange'
            else:
                return 'red'
        latest['color'] = latest.apply(color_for, axis=1)

        fig_site = px.bar(latest, x='site_id', y='solar_pct_site',
                          title='Solar % by site (latest month) vs site target',
                          color='color',
                          color_discrete_map={'green':'#1A9C2C','orange':'#FFA500','red':'#D83B01','gray':'#9AA0A6'},
                          hover_data={'target_pct': ':.1f', 'solar_pct_site': ':.1f'})
        for _, r in latest.iterrows():
            fig_site.add_shape(type='line', x0=r['site_id'], x1=r['site_id'],
                               y0=r['target_pct'], y1=r['target_pct'],
                               line=dict(color='black', width=2, dash='dash'))
        fig_site.update_layout(yaxis_title='% Solar', xaxis_title='Site')
        st.plotly_chart(fig_site, use_container_width=True)

st.subheader("Electricity – Invoice vs Budget")
cost = apply_filters(data.get('electricity_costs', pd.DataFrame()), bu_sel, site_sel, region_sel, date_sel, data)
if not cost.empty:
    inv_sum = cost.get('invoice_amount', pd.Series(dtype=float)).sum(skipna=True)
    bud_sum = cost.get('budget_amount', pd.Series(dtype=float)).sum(skipna=True)
    var = inv_sum - bud_sum if pd.notna(inv_sum) and pd.notna(bud_sum) else None
    var_pct = (var / bud_sum * 100) if var is not None and bud_sum not in (None, 0) else None
    k1, k2, k3, k4 = st.columns(4)
    with k1: kpi(f"Invoice total ({CFG['app']['currency']})", f"{inv_sum:,.2f}")
    with k2: kpi(f"Budget total ({CFG['app']['currency']})", f"{bud_sum:,.2f}")
    with k3: kpi(f"Variance ({CFG['app']['currency']})", f"{var:,.2f}" if var is not None else None)
    with k4: kpi("Variance %", f"{var_pct:.1f}%" if var_pct is not None else None)

    if 'date' in cost.columns:
        st.plotly_chart(px.line(cost.sort_values('date'), x='date', y=['invoice_amount', 'budget_amount'],
                                color='site_id', title='Invoice vs Budget by site'),
                        use_container_width=True)
        latest = cost.sort_values('date').groupby('site_id').tail(1).copy()
        latest['variance'] = latest['invoice_amount'] - latest['budget_amount']
        st.plotly_chart(px.bar(latest, x='site_id', y='variance', title='Variance by site (latest month)'),
                        use_container_width=True)

st.subheader("Water")
wat = apply_filters(data.get('water', pd.DataFrame()), bu_sel, site_sel, region_sel, date_sel, data)
if not wat.empty and 'withdrawal_m3' in wat.columns:
    withdraw = wat['withdrawal_m3'].sum()
    recycled = wat.get('recycled_m3', pd.Series(dtype=float)).sum()
    pct_rec = (recycled / withdraw) if withdraw and withdraw > 0 else None
    k1, k2, k3 = st.columns(3)
    with k1: kpi("Withdrawal (m³)", f"{withdraw:,.0f}")
    with k2: kpi("Recycled (m³)", f"{recycled:,.0f}")
    with k3: kpi("Recycling ratio", f"{pct_rec:.1%}" if pct_rec is not None else None)

st.subheader("Waste")
wst = apply_filters(data.get('waste', pd.DataFrame()), bu_sel, site_sel, region_sel, date_sel, data)
if not wst.empty and 'generated_tonnes' in wst.columns:
    gen = wst['generated_tonnes'].sum()
    rec = wst.get('recycled_tonnes', pd.Series(dtype=float)).sum()
    pct = (rec / gen * 100) if gen and gen > 0 else None
    k1, k2, k3 = st.columns(3)
    with k1: kpi("Generated (t)", f"{gen:,.0f}")
    with k2: kpi("Recycled (t)", f"{rec:,.0f}")
    with k3: kpi("Recycled %", f"{pct:.1f}%" if pct is not None else None)

st.subheader("Health & Safety")
saf = apply_filters(data.get('safety', pd.DataFrame()), bu_sel, site_sel, region_sel, date_sel, data)
if not saf.empty and {'recordables', 'hours_worked'}.issubset(saf.columns):
    saf = saf.copy()
    saf['TRIR'] = saf['recordables'] * 200000 / saf['hours_worked'].replace(0, pd.NA)
    trir = saf['TRIR'].mean(skipna=True)
    kpi("TRIR", f"{trir:.2f}", help_text="Total Recordable Incident Rate")

st.subheader("Workforce & Diversity")
wrk = apply_filters(data.get('workforce', pd.DataFrame()), bu_sel, site_sel, region_sel, date_sel, data)
if not wrk.empty and {'headcount', 'female_pct'}.issubset(wrk.columns):
    head = wrk['headcount'].sum()
    female = wrk['female_pct'].mean()
    c1, c2 = st.columns(2)
    with c1: kpi("Headcount", f"{head:,.0f}")
    with c2: kpi("Female %", f"{female:.1f}%")

st.subheader("Sites Map")
sites = data.get('sites', pd.DataFrame())
if not sites.empty and {'latitude', 'longitude'}.issubset(sites.columns):
    st.map(sites.rename(columns={'latitude': 'lat', 'longitude': 'lon'}))
else:
    st.caption("Add latitude/longitude in sites.csv to enable map view.")

st.divider()
st.caption("© ESG Dashboard • Built with Streamlit • Aligns to GHG Protocol/SASB/CSRD concepts")
