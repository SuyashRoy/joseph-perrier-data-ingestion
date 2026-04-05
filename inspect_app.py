import json
import pandas as pd
import streamlit as st
from sqlalchemy import create_engine, text
from config import DB_PATH

st.set_page_config(page_title="Joseph Perrier Inspector", page_icon="🍾", layout="wide")

engine = create_engine(f"sqlite:///{DB_PATH}", echo=False)


@st.cache_data(ttl=60)
def load_table(table_name: str) -> pd.DataFrame:
    return pd.read_sql_table(table_name, engine)


def to_csv(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode("utf-8")


st.title("Joseph Perrier Data Inspector")

tab_winery, tab_products, tab_media, tab_sources, tab_export = st.tabs(
    ["Winery", "Products", "Media", "Source Pages", "Export"]
)

### Winery Overview
with tab_winery:
    df = load_table("winery")
    if df.empty:
        st.warning("No winery data found. Run the scraper first.")
    else:
        w = df.iloc[0]
        col1, col2 = st.columns([2, 1])
        with col1:
            st.header(w.get("name", ""))
            if w.get("description"):
                st.write(w["description"])
        with col2:
            st.metric("Founded", w.get("founded_year", "N/A"))
            st.metric("Region", w.get("region", "N/A"))
            st.metric("Country", w.get("country", "N/A"))
            if w.get("appellation"):
                st.metric("Appellation", w["appellation"])
            if w.get("vineyard_hectares"):
                st.metric("Vineyard", f"{w['vineyard_hectares']:.0f} ha")
            if w.get("website_url"):
                st.markdown(f"[Website]({w['website_url']})")

        #### Vineyard & Terroir
        if w.get("terroir_description") or w.get("vineyard_villages_json"):
            st.subheader("Vineyard & Terroir")
            v_col1, v_col2 = st.columns(2)
            with v_col1:
                if w.get("terroir_description"):
                    st.write(w["terroir_description"])
                if w.get("vineyard_villages_json"):
                    try:
                        villages = json.loads(w["vineyard_villages_json"])
                        if villages:
                            st.markdown(f"**Villages:** {', '.join(villages)}")
                    except (json.JSONDecodeError, TypeError):
                        pass
            with v_col2:
                if w.get("winery_grape_varieties_json"):
                    try:
                        grapes = json.loads(w["winery_grape_varieties_json"])
                        if grapes:
                            st.markdown("**Grape Varieties:**")
                            for g in grapes:
                                name = g["name"] if isinstance(g, dict) else g
                                gtype = g.get("type", "") if isinstance(g, dict) else ""
                                label = f"- {name}" + (f" *({gtype})*" if gtype else "")
                                st.markdown(label)
                    except (json.JSONDecodeError, TypeError):
                        pass
                if w.get("certifications_json"):
                    try:
                        certs = json.loads(w["certifications_json"])
                        if certs:
                            st.markdown("**Certifications:**")
                            for c in certs:
                                st.markdown(f"- {c}")
                    except (json.JSONDecodeError, TypeError):
                        pass

        if w.get("sustainability_notes"):
            st.subheader("Sustainability")
            st.write(w["sustainability_notes"])

        #### Adding Winery Images
        media_df = load_table("media")
        winery_images = media_df[
            (media_df["entity_type"] == "winery") & (media_df["media_type"] == "image")
        ]
        if not winery_images.empty:
            st.subheader("Winery Images")
            cols = st.columns(min(4, len(winery_images)))
            for i, (_, img) in enumerate(winery_images.head(8).iterrows()):
                with cols[i % len(cols)]:
                    st.image(img["url"], caption=img.get("alt_text", ""), use_container_width=True)


### Products View
with tab_products:
    df = load_table("product_cuvee")
    if df.empty:
        st.warning("No product data found. Run the scraper first.")
    else:
        st.subheader("Filters")
        filter_cols = st.columns(3)
        with filter_cols[0]:
            collections = ["All"] + sorted(df["collection"].dropna().unique().tolist())
            sel_collection = st.selectbox("Collection", collections)
        with filter_cols[1]:
            categories = ["All"] + sorted(df["category"].dropna().unique().tolist())
            sel_category = st.selectbox("Category", categories)
        with filter_cols[2]:
            vintage_filter = st.selectbox("Vintage", ["All", "Vintage only", "Non-vintage only"])

        filtered = df.copy()
        if sel_collection != "All":
            filtered = filtered[filtered["collection"] == sel_collection]
        if sel_category != "All":
            filtered = filtered[filtered["category"] == sel_category]
        if vintage_filter == "Vintage only":
            filtered = filtered[filtered["is_vintage"] == 1]
        elif vintage_filter == "Non-vintage only":
            filtered = filtered[filtered["is_vintage"] == 0]

        st.subheader(f"Products ({len(filtered)})")

        display_cols = ["name", "collection", "category", "vintage", "price_eur"]
        available_cols = [c for c in display_cols if c in filtered.columns]
        st.dataframe(
            filtered[available_cols].reset_index(drop=True),
            use_container_width=True,
            hide_index=True,
        )

        #### Adding Product Details
        st.subheader("Product Details")
        product_names = filtered["name"].tolist()
        if product_names:
            selected = st.selectbox("Select a product", product_names)
            row = filtered[filtered["name"] == selected].iloc[0]

            detail_col1, detail_col2 = st.columns(2)
            with detail_col1:
                st.markdown(f"**Name:** {row.get('name', '')}")
                if row.get("subtitle"):
                    st.markdown(f"**Subtitle:** {row['subtitle']}")
                st.markdown(f"**Collection:** {row.get('collection', 'N/A')}")
                st.markdown(f"**Category:** {row.get('category', 'N/A')}")
                st.markdown(f"**Vintage:** {row.get('vintage', 'NV')}")
                if row.get("price_eur"):
                    st.markdown(f"**Price:** {row['price_eur']:.2f} EUR")
                if row.get("blend"):
                    st.markdown(f"**Blend:** {row['blend']}")
                if row.get("dosage"):
                    st.markdown(f"**Dosage:** {row['dosage']}")
                if row.get("aging_duration"):
                    st.markdown(f"**Aging:** {row['aging_duration']}")

            with detail_col2:
                if row.get("grape_varieties"):
                    try:
                        grapes = json.loads(row["grape_varieties"])
                        if grapes:
                            st.markdown(f"**Grape Varieties:** {', '.join(grapes)}")
                    except (json.JSONDecodeError, TypeError):
                        pass
                if row.get("awards_json"):
                    try:
                        awards = json.loads(row["awards_json"])
                        if awards:
                            st.markdown("**Awards:**")
                            for a in awards:
                                st.markdown(f"- {a.get('source', '')}: {a.get('score', '')}")
                    except (json.JSONDecodeError, TypeError):
                        pass
                if row.get("bottle_sizes_json"):
                    try:
                        sizes = json.loads(row["bottle_sizes_json"])
                        if sizes:
                            st.markdown(f"**Bottle Sizes:** {', '.join(sizes)}")
                    except (json.JSONDecodeError, TypeError):
                        pass

            if row.get("description"):
                st.markdown("**Description:**")
                st.write(row["description"])

            tasting_data = []
            if row.get("tasting_eye"):
                tasting_data.append(("To the Eye", row["tasting_eye"]))
            if row.get("tasting_nose"):
                tasting_data.append(("On the Nose", row["tasting_nose"]))
            if row.get("tasting_palate"):
                tasting_data.append(("On the Palate", row["tasting_palate"]))
            if row.get("food_pairing"):
                tasting_data.append(("Food Pairing", row["food_pairing"]))

            if tasting_data:
                st.markdown("---")
                st.markdown("**Tasting Notes:**")
                for label, content in tasting_data:
                    st.markdown(f"**{label}:** {content}")

            #### Adding Product images
            media_df = load_table("media")
            product_images = media_df[
                (media_df["entity_type"] == "product")
                & (media_df["entity_id"] == row["id"])
                & (media_df["media_type"] == "image")
            ]
            if not product_images.empty:
                st.markdown("---")
                st.markdown("**Images:**")
                img_cols = st.columns(min(4, len(product_images)))
                for i, (_, img) in enumerate(product_images.head(8).iterrows()):
                    with img_cols[i % len(img_cols)]:
                        st.image(img["url"], caption=img.get("alt_text", ""), use_container_width=True)

            if row.get("source_url"):
                st.markdown(f"[Source page]({row['source_url']})")


### Media View
with tab_media:
    df = load_table("media")
    if df.empty:
        st.warning("No media data found. Run the scraper first.")
    else:
        filter_cols = st.columns(2)
        with filter_cols[0]:
            entity_filter = st.selectbox("Entity Type", ["All", "winery", "product"], key="media_entity")
        with filter_cols[1]:
            type_filter = st.selectbox("Media Type", ["All", "image", "video"], key="media_type")

        filtered = df.copy()
        if entity_filter != "All":
            filtered = filtered[filtered["entity_type"] == entity_filter]
        if type_filter != "All":
            filtered = filtered[filtered["media_type"] == type_filter]

        st.subheader(f"Media ({len(filtered)})")

        images = filtered[filtered["media_type"] == "image"]
        videos = filtered[filtered["media_type"] == "video"]

        if not images.empty:
            st.markdown(f"**Images ({len(images)}):**")
            cols = st.columns(4)
            for i, (_, img) in enumerate(images.head(20).iterrows()):
                with cols[i % 4]:
                    st.image(img["url"], caption=img.get("alt_text", "")[:50], use_container_width=True)

        if not videos.empty:
            st.markdown(f"**Videos ({len(videos)}):**")
            for _, vid in videos.iterrows():
                st.markdown(f"- [{vid['url']}]({vid['url']})")

        st.markdown("---")
        st.markdown("**Full table:**")
        st.dataframe(
            filtered[["id", "entity_type", "entity_id", "media_type", "url", "alt_text"]].reset_index(drop=True),
            use_container_width=True,
            hide_index=True,
        )


### Source Pages
with tab_sources:
    df = load_table("source_page")
    if df.empty:
        st.warning("No source page data found. Run the scraper first.")
    else:
        type_filter = st.selectbox(
            "Page Type",
            ["All"] + sorted(df["page_type"].dropna().unique().tolist()),
            key="source_type",
        )
        filtered = df.copy()
        if type_filter != "All":
            filtered = filtered[filtered["page_type"] == type_filter]

        st.subheader(f"Crawled Pages ({len(filtered)})")
        st.dataframe(
            filtered[["url", "page_type", "status_code", "fetched_at", "content_hash"]].reset_index(drop=True),
            use_container_width=True,
            hide_index=True,
        )

        st.subheader("Status Code Breakdown")
        status_counts = filtered["status_code"].value_counts().reset_index()
        status_counts.columns = ["Status Code", "Count"]
        st.bar_chart(status_counts.set_index("Status Code"))


### Export
with tab_export:
    st.subheader("Export Data")
    st.write("Download any table as CSV or the full database as JSON.")

    tables = ["winery", "product_cuvee", "media", "source_page"]
    for table_name in tables:
        df = load_table(table_name)
        col1, col2 = st.columns([3, 1])
        with col1:
            st.markdown(f"**{table_name}** ({len(df)} rows)")
        with col2:
            st.download_button(
                label=f"Download {table_name}.csv",
                data=to_csv(df),
                file_name=f"{table_name}.csv",
                mime="text/csv",
                key=f"dl_{table_name}",
            )

    st.markdown("---")
    st.subheader("Full JSON Export")
    all_data = {}
    for table_name in tables:
        df = load_table(table_name)
        all_data[table_name] = df.to_dict(orient="records")
    json_bytes = json.dumps(all_data, indent=2, default=str).encode("utf-8")
    st.download_button(
        label="Download all tables as JSON",
        data=json_bytes,
        file_name="joseph_perrier_data.json",
        mime="application/json",
        key="dl_all_json",
    )
