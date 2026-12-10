"""Halaman user untuk monitoring, analitik, dan insight."""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st
from sklearn.metrics import davies_bouldin_score, silhouette_score

from analytics.elbow import calculate_elbow
from analytics.insight import summarize
from analytics.kmeans_model import fit_model
from analytics.normalize import zscore
from dashboard.charts import (
    PALETTE,
    analisis_outlier_pihps,
    cluster_boxplot,
    cluster_boxplot_by_month,
    clustering_scatter,
    comparison_chart,
    elbow_chart,
    jisdor_chart,
    price_choropleth,
    silhouette_plot,
    trend_chart,
)
from dashboard.components import (
    render_cluster_table,
    render_empty,
    render_insight_card,
    render_jisdor_note,
    render_kpi,
    render_section_head,
)
from dashboard.data import load_geojson_jateng, map_price_summary, region_coverage


def rupiah(value: float | int | None) -> str:
    """Memformat nominal rupiah tanpa desimal."""

    # Nilai kosong menjadi tanda pisah; nol tetap ditampilkan sebagai Rp 0.
    if value is None or pd.isna(value):
        return "—"
    return f"Rp {float(value):,.0f}".replace(",", ".")


def integer(value: int | None) -> str:
    """Memformat bilangan dengan pemisah ribuan Indonesia."""

    # Pemisah ribuan diubah menjadi titik hanya untuk tampilan, bukan nilai hitung.
    if value is None:
        return "—"
    return f"{value:,}".replace(",", ".")


def period_label(harga: pd.DataFrame, month: str, year: int) -> str:
    """Menghasilkan label periode ringkas untuk konteks kartu."""

    # Label mengikuti pilihan periode, bukan rentang tanggal observasi sebenarnya.
    if harga.empty:
        return f"{month} {year}" if month != "Semua bulan" else f"Tahun {year}"
    dates = harga["Tanggal"].dropna()
    if month != "Semua bulan":
        return f"{month} {year}"
    return f"01 Jan - 31 Des {year}" if not dates.empty else f"Tahun {year}"


@st.cache_data(show_spinner=False)
# Model memakai histori penuh pada pemanggilan utama agar cluster stabil terhadap filter monitoring.
def calculate_clustering(harga: pd.DataFrame) -> dict[str, Any]:
    """Menghasilkan fitur, elbow, model, evaluasi, dan insight clustering.

    Analisis memakai seluruh histori harga yang tersedia, bukan hasil filter
    tampilan, sehingga hasil cluster stabil untuk kebutuhan monitoring.
    """

    # Satu baris fitur mewakili satu wilayah dari seluruh data masukan. Halaman
    # analisis mengirim histori penuh; fungsi ini sendiri tidak memuat data baru.
    # Cache menyimpan hasil menurut masukan agar perhitungan sama tidak diulang.
    # Mean_Harga adalah rerata, Std_Harga simpangan baku sampel (ddof=1), dan
    # N_Observasi menghitung harga tidak kosong, tetapi bukan fitur K-Means.
    features = harga.groupby("Kabupaten")["Harga"].agg(
        Mean_Harga="mean", Std_Harga="std", N_Observasi="count"
    ).reset_index()
    # Z-score menyetarakan kedua fitur dengan rerata dan simpangan baku antarwilayah;
    # params menyimpan parameter normalisasi, bukan parameter ramalan.
    normalized, params = zscore(features)
    # Satu observasi per wilayah atau fitur konstan dapat menghasilkan NaN.
    # valid hanya membatasi jumlah wilayah/K; fit_model tetap menerima normalized
    # utuh, sehingga baris NaN belum otomatis dikeluarkan saat pelatihan.
    valid = normalized.dropna(subset=["Mean_Harga", "Std_Harga"]).copy()
    # Kandidat K=1 sampai min(10, jumlah baris valid). WCSS ialah jumlah kuadrat
    # jarak ke centroid pada fitur Z-score, bukan ukuran kesalahan prediksi.
    elbow = calculate_elbow(normalized)
    if len(valid) < 2:
        raise ValueError("Jumlah wilayah valid untuk clustering belum mencukupi.")
    # Ambil kandidat pertama dengan WCSS <= setengah WCSS sebelumnya: penurunan
    # sedikitnya 50%, BUKAN titik perlambatan penurunan pada kurva Elbow.
    # Jika tidak ada, min(3, jumlah wilayah valid) hanya pilihan cadangan;
    # angka 3 dan tulisan "optimal" di UI bukan bukti optimum statistik.
    k = next(
        (
            row["K"]
            for index, row in enumerate(elbow[1:], 1)
            if row["WCSS"] <= elbow[index - 1]["WCSS"] * 0.5
        ),
        min(3, len(valid)),
    )
    # K dibatasi 2 hingga jumlah wilayah valid; model memakai n_init=10 dan seed 42.
    # Evaluasi perlu 2 sampai n_sampel-1 label berbeda; sedikit wilayah atau fitur
    # identik tetap bisa menggagalkan metrik meskipun batas K ini terpenuhi.
    k = max(2, min(int(k), len(valid)))
    labels, centroids = fit_model(normalized, k)
    # Evaluasi numerik memakai fitur Z-score dan label yang disejajarkan lewat indeks.
    # Silhouette lebih tinggi biasanya lebih terpisah; DBI lebih rendah lebih baik.
    # Keduanya evaluasi internal, bukan akurasi terhadap label kebenaran.
    matrix = normalized[["Mean_Harga", "Std_Harga"]].dropna()
    labels_for_evaluation = labels.loc[matrix.index, "Cluster"]
    silhouette = float(silhouette_score(matrix, labels_for_evaluation))
    dbi = float(davies_bouldin_score(matrix, labels_for_evaluation))
    # Ringkasan kembali ke rupiah: rerata fitur wilayah per cluster, bukan rerata
    # seluruh baris harga berbobot banyaknya observasi.
    summary, insight = summarize(features, labels)
    return {
        "features": features,
        "normalized": normalized,
        "params": params,
        "elbow": elbow,
        "k": k,
        "labels": labels,
        "centroids": centroids,
        "silhouette": silhouette,
        "dbi": dbi,
        "summary": summary,
        "insight": insight,
    }


def _pct_change(current: float | None, previous: float | None) -> str:
    """Menghitung perubahan relatif sederhana untuk catatan KPI."""

    # Nol juga dianggap tidak tersedia; current/previous nol atau None tidak
    # menampilkan persen. Ini sekaligus menghindari pembagian dengan nol.
    if not current or not previous:
        return ""
    change = (current - previous) / previous * 100
    return f"{change:+.1f}% vs tahun lalu"


def cluster_label(value: Any) -> int:
    """Menormalkan label cluster menjadi bilangan bulat."""

    # Nomor cluster hanya identitas kelompok, bukan urutan kualitas wilayah.
    return int(value)


def render_header(year: int, source: str, month: str, history_data: pd.DataFrame | None = None) -> None:
    """Merender hero header dengan periode monitoring atau cakupan historis."""

    # Rentang 01-31 adalah teks header, bukan pemeriksaan kelengkapan hari.
    # Jika histori diberikan, tahun minimum-maksimum menggantikan label filter.
    period = "01 Jan - 31 Des" if month == "Semua bulan" else f"01 - 31 {month}"
    period_label = f"{period} {year}"
    if history_data is not None and not history_data.empty:
        dates = pd.to_datetime(history_data["Tanggal"])
        period_label = f"Histori penuh · {dates.min():%Y}–{dates.max():%Y}"
    # Nama sumber mengikuti teks source; header tidak menguji koneksi basis data.
    source_label = f"SIHATI · {source}"
    st.markdown(
        f"""
        <div class="hero-band">
          <div>
            <div><span class="eyebrow" style="display:inline;">PEMANTAUAN KOMODITAS · JAWA TENGAH</span></div>
            <h1>Dashboard Pemantauan Harga Bawang Putih</h1>
            <p>Monitoring Harga Harian Bawang Putih Jawa Tengah · <b>Sumber: {source_label}</b></p>
          </div>
          <div class="header-chips">
            <span class="header-chip"><span class="status-dot"></span>{period_label}</span>
            <span class="header-chip">Provinsi Jawa Tengah</span>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


# Nilai KPI dihitung dari dataframe terfilter, bukan dari seluruh histori.
def render_kpi_strip(
    harga: pd.DataFrame,
    jisdor: pd.DataFrame,
    month: str,
    year: int,
    full_harga: pd.DataFrame,
    selected_regions: list[str] | None = None,
    selected_date=None,
) -> None:
    """Merender KPI dan cakupan wilayah berdasarkan filter aktif."""

    # Tanpa pilihan wilayah, pembanding mencakup semua nama pada full_harga, bukan
    # otomatis seluruh wilayah administratif Jawa Tengah. Jika ada pilihan, hanya
    # wilayah terpilih dihitung. available/missing berdasarkan keberadaan baris.
    # Pengolahan hulu membuang harga 0/kosong; fungsi ini tidak membersihkannya lagi.
    # Dari data bersih, kekosongan tidak bisa dipastikan akibat nol, kosong, atau
    # tidak tercatat; wilayah yang tak pernah masuk dataset tidak ikut terhitung.
    coverage = region_coverage(full_harga, harga, selected_regions or [])
    periode = selected_date.strftime("%d/%m/%Y") if selected_date else (
        f"{month} {year}" if month != "Semua bulan" else f"tahun {year}"
    )
    # Nol observasi tetap menjelaskan 0 dari total jika ada wilayah pembanding,
    # lalu berhenti sebelum membuat kartu. Nol data tidak berarti harga Rp 0.
    if harga.empty:
        render_empty("Belum ada observasi harga valid untuk filter yang dipilih.")
        if coverage["missing"]:
            st.info(
                f"0 dari {coverage['total']} wilayah memiliki observasi harga valid pada {periode}. "
                f"Wilayah tanpa observasi valid: {', '.join(coverage['missing'])}. "
                "Tidak tersedia setelah pengolahan data; penyebabnya tidak dapat dipastikan dari data bersih saja."
            )
        return
    # Pembanding tahun lalu mengikuti tahun/bulan dan wilayah yang muncul sekarang.
    # Tanggal spesifik tidak dicocokkan ke tanggal tahun lalu; cakupan bisa berbeda.
    # NamaBulan harus sama persis dengan month; normalisasi dilakukan pemanggil.
    previous_year = full_harga[full_harga["Tahun"].eq(year - 1)]
    if month != "Semua bulan":
        previous_year = previous_year[previous_year["NamaBulan"].eq(month)]
    if not previous_year.empty:
        previous_year = previous_year[previous_year["Kabupaten"].isin(harga["Kabupaten"].unique())]
    # Harga memakai hasil filter; rerata berbobot baris, bukan bobot setara wilayah.
    # JISDOR terakhir ialah tanggal terakhir pada jisdor masukan, bukan kurs langsung.
    kpi = {
        "average": float(harga["Harga"].mean()),
        "maximum": int(harga["Harga"].max()),
        "minimum": int(harga["Harga"].min()),
        "regions": int(harga["Kabupaten"].nunique()),
        "last_kurs": int(jisdor.sort_values("Tanggal")["Kurs"].iloc[-1]) if not jisdor.empty else None,
    }
    previous_average = float(previous_year["Harga"].mean()) if not previous_year.empty else None
    columns = st.columns(5, gap="small")
    movement = _pct_change(kpi["average"], previous_average) or "Data terfilter"
    cards = [
        ("Harga rata-rata", rupiah(kpi["average"]), "<small>/kg</small>", "badge-cool", "Rata-rata", movement, "Rp", "#2F6BE4"),
        ("Harga tertinggi", rupiah(kpi["maximum"]), "<small>/kg</small>", "badge-warm", "Maks", "Periode terfilter", "↗", "#C24D4D"),
        ("Harga terendah", rupiah(kpi["minimum"]), "<small>/kg</small>", "badge-safe", "Min", "Periode terfilter", "↘", "#0F8A7E"),
        ("Jumlah kabupaten", integer(kpi["regions"]), "<small>wilayah</small>", "badge-cool", "Data", "Memiliki observasi", "⌖", "#8B5CF6"),
        ("JISDOR terakhir", rupiah(kpi["last_kurs"]), "<small>/ USD</small>", "badge-warm", "Kurs", "Data pendukung", "$", "#B7791F"),
    ]
    for column, card in zip(columns, cards):
        label, value, suffix, badge, badge_text, note, icon, accent = card
        with column:
            st.markdown(
                f"""
                <div class="kpi-card" style="--accent:{accent}">
                  <div class="kpi-head"><span class="kpi-label">{label}</span><span class="kpi-icon">{icon}</span></div>
                  <div class="kpi-value">{value}&nbsp;{suffix}</div>
                  <div class="kpi-note"><span class="kpi-badge {badge}">{badge_text}</span><span class="kpi-detail">{note}</span></div>
                </div>
                """,
                unsafe_allow_html=True,
            )

    # Pesan membedakan sebagian/seluruh cakupan. Wilayah tanpa observasi tidak
    # diisi harga nol dan tidak dimasukkan ke rerata harga.
    if coverage["missing"]:
        st.info(
            f"{len(coverage['available'])} dari {coverage['total']} wilayah "
            f"{'terpilih' if selected_regions else 'dalam dataset'} memiliki observasi harga valid pada {periode}. "
            f"Wilayah tanpa observasi valid: {', '.join(coverage['missing'])}. "
            "KPI harga hanya dihitung dari observasi yang tersedia; data bersih tidak menunjukkan "
            "apakah kekosongan berasal dari nilai 0, nilai kosong, atau pengamatan yang tidak tercatat."
        )
    else:
        st.caption(
            f"Seluruh {coverage['total']} wilayah {'terpilih' if selected_regions else 'dalam dataset'} "
            f"memiliki setidaknya satu observasi harga valid pada {periode}."
        )


# Overview menggabungkan peta histori penuh dengan grafik deskriptif terfilter.
def render_overview(
    harga: pd.DataFrame,
    jisdor: pd.DataFrame,
    month: str,
    year: int,
    full_harga: pd.DataFrame,
    *,
    show_kpi: bool = True,
    show_map: bool = True,
    show_trend: bool = True,
    show_comparison: bool = True,
    show_kmeans: bool = True,
    show_insight: bool = True,
    show_jisdor: bool = True,
) -> None:
    """Merender tampilan utama lengkap mengikuti referensi."""

    # harga/jisdor mengikuti filter monitoring; full_harga dipakai peta dan model.
    # show_* hanya mengatur visibilitas. KPI di sini tidak meneruskan pilihan
    # wilayah/tanggal; alur utama merender KPI terpisah dengan parameter lengkap.
    if show_kpi:
        render_kpi_strip(harga, jisdor, month, year, full_harga)
    if harga.empty:
        render_empty("Belum ada data harga untuk filter yang dipilih.")
        return

    # Statistik pendamping memakai hasil filter. Puncak ialah satu baris tertinggi;
    # selisih membandingkan rerata wilayah tertinggi dan terendah.
    # Jika harga kosong, return di atas menghentikan juga peta/model histori penuh.
    total_average = float(harga["Harga"].mean())
    region_average = harga.groupby("Kabupaten")["Harga"].mean()
    top_region = region_average.idxmax() if not region_average.empty else "—"
    top_value = float(region_average.max()) if not region_average.empty else 0.0
    bottom_value = float(region_average.min()) if not region_average.empty else 0.0
    spread = top_value - bottom_value
    peak = harga.sort_values("Harga", ascending=False).iloc[0]
    region_count = int(harga["Kabupaten"].nunique())
    lowest_region = region_average.idxmin() if not region_average.empty else "—"

    # Histori penuh memperluas cakupan, bukan menjamin semua wilayah terisi:
    # tetap perlu observasi dan nama cocok pada GeoJSON. Warna memakai kuartil
    # rerata harga, bukan label K-Means.
    # Peta choropleth harga (memakai histori penuh agar seluruh kabupaten terisi)
    if show_map:
        geojson = load_geojson_jateng()
        if geojson is not None:
            with st.container(key="map_card"):
                render_section_head("Peta Sebaran Harga Jawa Tengah", "Rata-rata harga historis per kabupaten (seluruh periode data)", "Histori penuh")
                summary_map = map_price_summary(full_harga)
                if summary_map.empty:
                    render_empty("Belum ada data harga untuk peta.")
                else:
                    st.plotly_chart(price_choropleth(geojson, summary_map), width="stretch", config={"displaylogo": False})

    # Tren dan perbandingan
    if show_trend or show_comparison:
        left, right = st.columns([1.42, 1], gap="medium")
        if show_trend:
            with left:
                with st.container(key="trend_card"):
                    render_section_head("Tren Harga Bawang Putih", "Fluktuasi harga harian rata-rata se-Jawa Tengah", f"{month} {year}" if month != "Semua bulan" else f"Tahun {year}")
                    st.plotly_chart(trend_chart(harga), width="stretch", config={"displaylogo": False})
                    st.markdown(
                        f'<div class="trend-foot"><span>Rerata se-Jateng: <b>{rupiah(total_average)}</b> /kg</span><span>Puncak: <b>{rupiah(peak["Harga"])}</b> · {peak["NamaBulan"]} {int(peak["Tahun"])}</span></div>',
                        unsafe_allow_html=True,
                    )
        if show_comparison:
            with right:
                with st.container(key="comparison_card"):
                    render_section_head("Perbandingan Harga Antarwilayah", "Kabupaten dengan harga rata-rata tertinggi", "8 wilayah")
                    st.plotly_chart(comparison_chart(harga), width="stretch", config={"displaylogo": False})
                    st.markdown(
                        f'<div class="comparison-foot"><div><span>Tertinggi</span><b>{top_region}</b></div><div><span>Terendah</span><b>{lowest_region}</b></div><div><span>Selisih</span><b>{rupiah(spread)}</b></div></div>',
                        unsafe_allow_html=True,
                    )

    # TAMBAHAN: Tabel Top 10 Kabupaten dengan Harga Tertinggi (full width di bawah)
    if show_comparison and not harga.empty:
        with st.container(key="top10_card"):
            st.markdown("**Top 10 Kabupaten/Kota dengan Harga Tertinggi**")
            # Peringkat berdasarkan rerata terfilter; count adalah jumlah observasi,
            # bukan jumlah hari kalender atau bukti kelengkapan cakupan.
            top_regions = harga.groupby("Kabupaten")["Harga"].agg(["mean", "max", "count"]).reset_index()
            top_regions = top_regions.sort_values("mean", ascending=False).head(10)
            top_regions["mean"] = top_regions["mean"].apply(lambda x: f"Rp {x:,.0f}")
            top_regions["max"] = top_regions["max"].apply(lambda x: f"Rp {x:,.0f}")
            top_regions.columns = ["Kabupaten/Kota", "Rata-rata Harga", "Harga Tertinggi", "Jumlah Data"]
            
            # Tampilkan sebagai tabel vertikal dengan hide_index
            st.dataframe(
                top_regions,
                width="stretch",
                hide_index=True,
            )

    # K-Means dan insight
    if show_kmeans or show_insight:
        try:
            # Model/insight memakai histori penuh, bukan filter. Jika analisis gagal,
            # return di bawah turut menghentikan blok JISDOR berikutnya.
            result = calculate_clustering(full_harga)
        except (ValueError, KeyError) as error:
            st.error(f"Analisis clustering belum dapat ditampilkan: {error}")
            return
        if show_kmeans:
            render_cluster_section(result)
        if show_insight:
            render_insight_section(result)

    # JISDOR
    if show_jisdor:
        render_jisdor_section(jisdor)


def cluster_characteristic(row: Any, mean_values: pd.Series, std_values: pd.Series) -> str:
    """Menyusun karakteristik cluster dari posisi relatif centroid."""

    mean_level = "tinggi" if row.Mean_Harga >= mean_values.median() else "rendah"
    std_level = "tinggi" if row.Std_Harga >= std_values.median() else "rendah"
    return f"Harga {mean_level}, variasi {std_level}"


# Scatter dan tabel menjelaskan anggota serta karakteristik cluster hasil model.
def render_cluster_section(result: dict[str, Any]) -> None:
    """Merender blok K-Means pada dashboard utama."""

    render_section_head("K-Means Clustering", "Pengelompokan kabupaten/kota berdasarkan karakteristik harga bawang putih")
    left, right = st.columns([1.05, 1.15], gap="medium")
    with left:
        with st.container(key="cluster_chart_card"):
            st.markdown('<div class="surface-title">Visualisasi Cluster</div><div class="surface-note">Dimensi: rata-rata harga vs standar deviasi</div>', unsafe_allow_html=True)
            st.plotly_chart(clustering_scatter(result["features"], result["labels"]), width="stretch", config={"displaylogo": False})
            st.caption("Sumbu X: rata-rata harga (Rp/kg) · Sumbu Y: standar deviasi harga")
    with right:
        rows = []
        summary = result["summary"]
        for _, row in summary.sort_values("Mean_Harga", ascending=False).iterrows():
            rows.append({
                "cluster": cluster_label(row.Cluster),
                "members": f"{int(row.Jumlah)} kab/kota",
                "mean": rupiah(row.Mean_Harga),
                "std": rupiah(row.Std_Harga),
                "characteristic": cluster_characteristic(row, summary["Mean_Harga"], summary["Std_Harga"]),
            })
        render_cluster_table(rows, PALETTE)
        st.markdown('<div class="callout" style="margin-top:.6rem;"><b>Metode:</b> K-Means dengan fitur rata-rata harga dan standar deviasi historis. Jumlah cluster dipilih melalui Elbow Method.</div>', unsafe_allow_html=True)
        st.markdown(
            f'<div class="metric-strip"><span>Silhouette Score <b>{result["silhouette"]:.3f}</b></span><span>Davies-Bouldin Index <b>{result["dbi"]:.3f}</b></span><span>K optimal <b>{result["k"]}</b></span></div>',
            unsafe_allow_html=True,
        )


def render_insight_section(result: dict[str, Any]) -> None:
    """Merender kartu business insight per cluster."""

    render_section_head("Business Insight", "Interpretasi karakteristik cluster untuk kebutuhan monitoring")
    summary = result["summary"].sort_values("Cluster").reset_index(drop=True)
    mean_rank = summary["Mean_Harga"].rank(ascending=False)
    std_rank = summary["Std_Harga"].rank(ascending=False)

    columns = st.columns(len(summary), gap="small")
    for position, (column, row) in enumerate(zip(columns, summary.itertuples(index=False))):
        members = str(row.Anggota).split(", ")
        if mean_rank.loc[position] == 1:
            monitoring = "Rata-rata harga tertinggi. Prioritaskan pemantauan pasokan dan stabilitas harga antarkabupaten."
        elif std_rank.loc[position] == 1:
            monitoring = "Variasi harga paling besar. Pantau kesenjangan harga dan pergerakan antarwilayah."
        else:
            monitoring = "Rata-rata harga relatif rendah. Gunakan sebagai pembanding dalam evaluasi distribusi harga."
        with column:
            render_insight_card(
                cluster_label(row.Cluster), int(row.Jumlah), rupiah(row.Mean_Harga), rupiah(row.Std_Harga),
                ", ".join(members[:5]) + (", dll." if len(members) > 5 else ""),
                monitoring, PALETTE[position % len(PALETTE)],
            )


def render_jisdor_section(jisdor: pd.DataFrame) -> None:
    """Merender blok JISDOR pada dashboard utama."""

    render_section_head("Informasi JISDOR", "Data pendukung nilai tukar USD/IDR")
    if jisdor.empty:
        render_empty("Belum ada data JISDOR untuk periode yang dipilih.")
        return
    latest = jisdor.sort_values("Tanggal").iloc[-1]
    left, right = st.columns([1.15, 1], gap="medium")
    with left:
        render_jisdor_note(rupiah(latest["Kurs"]), latest["Tanggal"].strftime("%d %B %Y"))
    with right:
        with st.container(key="jisdor_chart_card"):
            st.markdown('<div class="surface-title">Pergerakan Kurs</div><div class="surface-note">Nilai tukar referensi Bank Indonesia pada periode terfilter</div>', unsafe_allow_html=True)
            st.plotly_chart(jisdor_chart(jisdor), width="stretch", config={"displaylogo": False})


def render_trend_page(harga: pd.DataFrame) -> None:
    """Merender halaman detail tren harga."""

    render_section_head("Tren harga harian", "Gunakan zoom untuk membaca periode tertentu")
    if harga.empty:
        render_empty()
        return
    show_average = st.toggle("Tampilkan rata-rata bergerak 30 hari", value=False)
    st.plotly_chart(trend_chart(harga, show_average), width="stretch", config={"displaylogo": False})
    st.caption("Rata-rata bergerak bersifat deskriptif; dashboard tidak melakukan forecasting.")


def render_comparison_page(harga: pd.DataFrame) -> None:
    """Merender halaman perbandingan antarwilayah."""

    if harga.empty:
        render_empty()
        return
    render_section_head("Perbandingan antarwilayah", "Posisi relatif rata-rata harga setiap kabupaten", f"{harga['Kabupaten'].nunique()} wilayah")
    st.plotly_chart(comparison_chart(harga), width="stretch", config={"displaylogo": False})


def render_monitoring_page(harga: pd.DataFrame) -> None:
    """Merender halaman pemantauan harga harian detail."""

    render_section_head("Pemantauan Harga Harian", "Detail harga bawang putih per kabupaten/kota dan tanggal")

    if harga.empty:
        render_empty("Belum ada data harga untuk filter yang dipilih.")
        return

    # Statistik ringkas
    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("Total Observasi", integer(len(harga)))
    with col2:
        st.metric("Kabupaten/Kota", integer(harga["Kabupaten"].nunique()))
    with col3:
        rentang = f"{harga['Tanggal'].min().strftime('%d/%m/%Y')} - {harga['Tanggal'].max().strftime('%d/%m/%Y')}"
        st.metric("Rentang Tanggal", rentang)

    # Tabel harga harian
    display_data = harga[["Tanggal", "Kabupaten", "Harga"]].copy()
    display_data = display_data.sort_values(["Tanggal", "Kabupaten"], ascending=[False, True])
    display_data["Harga"] = display_data["Harga"].apply(rupiah)
    display_data["Tanggal"] = display_data["Tanggal"].dt.strftime("%d %B %Y")

    st.dataframe(
        display_data,
        width="stretch",
        hide_index=True,
        column_config={
            "Tanggal": "Tanggal",
            "Kabupaten": "Kabupaten/Kota",
            "Harga": "Harga (Rp/kg)",
        },
    )

    # Analisis outlier dengan validasi PIHPS
    render_section_head("Analisis Outlier dengan Validasi PIHPS", "Deteksi harga ekstrem (IQR) dan pembandingan dengan PIHPS Bank Indonesia")
    try:
        outliers = analisis_outlier_pihps(harga)
    except Exception as error:  # noqa: BLE001 - fallback UI
        st.error(f"Analisis outlier belum dapat ditampilkan: {error}")
        outliers = pd.DataFrame()

    if outliers.empty:
        render_empty("Tidak ditemukan outlier pada data yang tersedia.")
    else:
        n_ekstrem = int(outliers["Status"].eq("Outlier ekstrem").sum())
        n_selisih_tinggi = int(outliers["Status"].eq("Selisih tinggi").sum())
        col_o1, col_o2, col_o3 = st.columns(3)
        with col_o1:
            st.metric("Outlier Teratas", integer(len(outliers)))
        with col_o2:
            st.metric("Outlier Ekstrem (>100%)", integer(n_ekstrem))
        with col_o3:
            st.metric("Selisih Tinggi (20-100%)", integer(n_selisih_tinggi))

        st.dataframe(
            outliers,
            width="stretch",
            hide_index=True,
            column_config={
                "Tanggal": "Tanggal",
                "Kabupaten": "Kabupaten/Kota",
                "Harga": "Harga SIHATI (Rp/kg)",
                "Referensi PIHPS": "Referensi PIHPS (Rp/kg)",
                "Selisih (%)": "Selisih (%)",
                "Status": "Status",
                "Level": "Level Pembanding",
            },
        )
        st.caption(
            "Outlier diidentifikasi per kabupaten/kota menggunakan metode Interquartile Range (IQR) "
            "terhadap distribusi harga wilayah tersebut. Selisih dihitung terhadap rata-rata PIHPS "
            "kabupaten/kota bila tersedia, atau rata-rata PIHPS Provinsi Jawa Tengah pada periode yang "
            "sama untuk kabupaten yang tidak tercakup dalam PIHPS. Tabel menampilkan 20 outlier dengan "
            "harga tertinggi. Sumber referensi: PIHPS Bank Indonesia (https://www.bi.go.id/hargapangan)."
        )


# Filter global disembunyikan; hanya dropdown tahun profiling bulanan yang tersedia.
def render_clustering_page(harga: pd.DataFrame) -> None:
    """Merender halaman analisis K-Means lengkap."""

    if harga.empty:
        render_empty()
        return
    dates = pd.to_datetime(harga["Tanggal"])
    st.info(
        f"Cakupan analisis: seluruh data harga valid periode {dates.min():%Y}–{dates.max():%Y} "
        f"dari {harga['Kabupaten'].nunique()} kabupaten/kota. Filter monitoring tidak diterapkan "
        "pada pengelompokan wilayah, jumlah cluster, grafik Elbow, Silhouette Plot, "
        "Silhouette Score, dan Davies-Bouldin Index."
    )
    try:
        result = calculate_clustering(harga)
    except (ValueError, KeyError) as error:
        st.error(f"Analisis clustering belum dapat ditampilkan: {error}")
        return

    # Section 1: Scatter Plot Cluster
    render_cluster_section(result)

    # Section 2: Evaluasi Cluster (Silhouette Plot + Metrik)
    render_section_head("Evaluasi Hasil Clustering", "Silhouette Plot dan metrik evaluasi cluster")
    col_plot, col_metrics = st.columns([2, 1])
    with col_plot:
        st.plotly_chart(
            silhouette_plot(result["features"], result["labels"], result["k"]),
            width="stretch",
            config={"displaylogo": False},
        )
    with col_metrics:
        st.metric("Silhouette Score", f"{result['silhouette']:.3f}")
        st.metric("Davies-Bouldin Index", f"{result['dbi']:.3f}")
        st.metric("Jumlah Cluster Optimal", result["k"])

    # Section 3: Box Plot Profiling Cluster
    render_section_head("Profil Distribusi Harga per Cluster", "Box plot menunjukkan distribusi harga pada setiap cluster")

    st.info(
        "Pengaturan tampilan profil: pilihan tahun hanya mengubah box plot distribusi harga "
        "per bulan. Keanggotaan cluster dan hasil evaluasi tetap menggunakan analisis historis "
        "penuh. Box plot keseluruhan juga tidak berubah mengikuti pilihan tahun."
    )
    # Filter tahun untuk box plot per bulan
    tahun_tersedia = sorted(harga["Tahun"].unique(), reverse=True)
    tahun_dipilih = st.selectbox("Pilih Tahun untuk Analisis per Bulan", tahun_tersedia, index=0, key="boxplot_tahun")

    col_box1, col_box2 = st.columns(2)
    with col_box1:
        st.markdown("**Distribusi Harga per Cluster (Keseluruhan)**")
        st.plotly_chart(
            cluster_boxplot(harga, result["labels"]),
            width="stretch",
            config={"displaylogo": False},
        )
    with col_box2:
        st.markdown(f"**Distribusi Harga per Cluster per Bulan ({tahun_dipilih})**")
        st.plotly_chart(
            cluster_boxplot_by_month(harga, result["labels"], tahun_dipilih),
            width="stretch",
            config={"displaylogo": False},
        )

    # Section 4: Elbow Method
    render_section_head("Elbow Method", "Penentuan jumlah cluster dari penurunan WCSS")
    st.plotly_chart(elbow_chart(result["elbow"], result["k"]), width="stretch", config={"displaylogo": False})
    st.caption("Cluster memakai data historis penuh. Filter halaman hanya memengaruhi monitoring deskriptif.")


# Insight berasal dari cluster histori penuh dan bukan hasil filter periode.
def render_insight_page(harga: pd.DataFrame) -> None:
    """Merender halaman business insight."""

    if harga.empty:
        render_empty()
        return
    dates = pd.to_datetime(harga["Tanggal"])
    st.info(
        f"Cakupan informasi: Business Insight disusun berdasarkan hasil K-Means dari seluruh "
        f"data harga valid periode {dates.min():%Y}–{dates.max():%Y}. Halaman ini tidak menggunakan "
        "filter Kabupaten/Kota, Tahun, Bulan, maupun Tanggal spesifik."
    )
    try:
        result = calculate_clustering(harga)
    except (ValueError, KeyError) as error:
        st.error(f"Insight belum dapat ditampilkan: {error}")
        return
    render_insight_section(result)
    st.markdown('<div class="callout" style="margin-top:1rem;"><b>Cara membaca:</b> cluster menunjukkan kemiripan pola statistik harga, bukan hubungan sebab-akibat dan bukan rekomendasi kebijakan otomatis.</div>', unsafe_allow_html=True)


# Halaman JISDOR hanya memakai filter waktu; JISDOR adalah data pendukung.
def render_jisdor_page(jisdor: pd.DataFrame) -> None:
    """Merender halaman informasi JISDOR."""

    if jisdor.empty:
        render_empty("Belum ada data JISDOR untuk filter waktu yang dipilih.")
        return
    render_jisdor_section(jisdor)

