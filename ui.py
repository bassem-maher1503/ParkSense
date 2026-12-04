"""
ParkSense | ui.py  (UI Tier)
----------------------------
Gradio web interface. Contains NO business rules: every action calls
ParkingService (logic.py) and turns ValidationError into a gr.Error toast.

Run:  python ui.py      ->  http://127.0.0.1:7860
"""
from __future__ import annotations

import html
import os

import gradio as gr

import database as db
from logic import CURRENCY, ParkingService, ValidationError, format_duration

service = ParkingService()

OCC_HEADERS = ["Level", "Car (free/total)", "EV (free/total)", "Free", "Occupied", "Occupancy %"]
ACTIVE_HEADERS = ["Plate", "Type", "Slot", "Level", "Entry", "Parked for", f"Fee so far ({CURRENCY})"]


def money(amount: int) -> str:
    return f"{amount} {CURRENCY}"


# --------------------------------------------------------------------------
# View builders (data -> what the components display)
# --------------------------------------------------------------------------
def occupancy_rows() -> list[list]:
    rows = []
    for lv in service.occupancy():
        car, ev = lv.get("Car", {}), lv.get("EV", {})
        rows.append([
            f"Level {lv['level']}",
            f"{car.get('free', 0)} / {car.get('total', 0)}",
            f"{ev.get('free', 0)} / {ev.get('total', 0)}",
            lv["free"], lv["occupied"], f"{lv['percent']}%",
        ])
    return rows


def slot_grid_html() -> str:
    """Colour-coded slot map. Colours are set on both text and background so it reads in light and dark mode."""
    cell = ("display:inline-block;min-width:74px;margin:3px;padding:6px 8px;border-radius:6px;"
            "text-align:center;font-size:13px;line-height:1.35;border:1px solid {border};"
            "background:{bg};color:{fg};")
    free = dict(bg="#d8f0df", fg="#0e4a26", border="#7cc59a")
    busy = dict(bg="#f8d9d9", fg="#6e1212", border="#d98a8a")
    out, current = [], None
    for s in service.slots():
        if s.level != current:
            if current is not None:
                out.append("</div>")
            current = s.level
            out.append(f"<div style='margin:6px 0 10px'><div style='font-weight:600;margin:8px 3px'>Level {s.level}</div>")
        style = cell.format(**(free if s.is_free else busy))
        tag = "EV " if s.type == "EV" else ""
        plate = html.escape(s.plate) if s.plate else "free"
        out.append(f"<span style='{style}'><b>{tag}{html.escape(s.id)}</b><br>{plate}</span>")
    out.append("</div>")
    out.append("<div style='margin:4px 3px;font-size:12px;opacity:.8'>Green = free, red = occupied. EV = charging slot.</div>")
    return "".join(out)


def active_rows() -> list[list]:
    rows = []
    for s in service.active_sessions():
        _, fee = service.preview_exit(s.plate)
        rows.append([s.plate, s.vehicle_type, s.slot_id, s.level,
                     s.entry.strftime("%Y-%m-%d %H:%M"), format_duration(s.duration()), fee])
    return rows


def revenue_md() -> str:
    r = service.revenue_summary()
    per_level = ", ".join(f"Level {k}: {money(v)}" for k, v in sorted(r["by_level"].items())) or "no closed sessions yet"
    return (f"**Total revenue:** {money(r['total_revenue'])}  \n"
            f"**Closed sessions:** {r['completed_sessions']}  |  **Currently parked:** {r['active_sessions']}  \n"
            f"**By level:** {per_level}")


def live_views():
    return occupancy_rows(), slot_grid_html(), active_rows(), revenue_md()


# --------------------------------------------------------------------------
# Event handlers
# --------------------------------------------------------------------------
def on_entry(plate: str, vehicle_type: str):
    try:
        s = service.enter_vehicle(plate, vehicle_type)
    except ValidationError as exc:
        raise gr.Error(str(exc))
    gr.Info(f"{s.plate} assigned to slot {s.slot_id} (Level {s.level}).")
    ticket = (f"### Entry registered\n"
              f"**Plate:** {s.plate} ({s.vehicle_type})  \n"
              f"**Assigned slot:** {s.slot_id}, Level {s.level}  \n"
              f"**Entry time:** {s.entry:%Y-%m-%d %H:%M:%S}")
    return (ticket, "", gr.Dropdown(choices=service.active_plates(), value=None), *live_views())


def on_preview(plate: str):
    if not plate:
        raise gr.Error("Select a vehicle plate first.")
    try:
        s, fee = service.preview_exit(plate)
    except ValidationError as exc:
        raise gr.Error(str(exc))
    return (f"### Fee preview (session still open)\n"
            f"**Plate:** {s.plate}  |  **Slot:** {s.slot_id}  \n"
            f"**Parked for:** {format_duration(s.duration())}  \n"
            f"**Fee if leaving now:** {money(fee)}")


def on_exit(plate: str):
    if not plate:
        raise gr.Error("Select a vehicle plate first.")
    try:
        s = service.exit_vehicle(plate)
    except ValidationError as exc:
        raise gr.Error(str(exc))
    gr.Info(f"{s.plate}: collect {money(s.fee)}. Slot {s.slot_id} is free again.")
    receipt = (f"### Payment receipt\n"
               f"**Plate:** {s.plate}  |  **Slot:** {s.slot_id} (now free)  \n"
               f"**Entry:** {s.entry:%Y-%m-%d %H:%M:%S}  \n"
               f"**Exit:** {s.exit:%Y-%m-%d %H:%M:%S}  \n"
               f"**Duration:** {format_duration(s.duration())}  \n"
               f"## Total fee: {money(s.fee)}")
    return (receipt, gr.Dropdown(choices=service.active_plates(), value=None), *live_views())


def on_refresh():
    return (gr.Dropdown(choices=service.active_plates()), *live_views())


def on_export():
    path = service.export_csv()
    gr.Info(f"Report saved: {path.name}")
    return str(path)


# --------------------------------------------------------------------------
# Layout
# --------------------------------------------------------------------------
def build_app() -> gr.Blocks:
    with gr.Blocks(title="ParkSense - Smart Parking Garage") as demo:
        gr.Markdown("# ParkSense\nSmart parking garage: entry, nearest-slot assignment, live occupancy and fees.")

        with gr.Tabs():
            # ---- UC1 ----
            with gr.Tab("Vehicle Entry"):
                with gr.Row():
                    with gr.Column(scale=1):
                        plate_in = gr.Textbox(label="Plate number", placeholder="e.g. DEF 5555")
                        type_in = gr.Radio(["Car", "EV"], value="Car", label="Vehicle type")
                        entry_btn = gr.Button("Register entry", variant="primary")
                    with gr.Column(scale=1):
                        entry_out = gr.Markdown("The assigned slot will appear here.")

            # ---- UC2 ----
            with gr.Tab("Exit & Payment"):
                with gr.Row():
                    with gr.Column(scale=1):
                        exit_plate = gr.Dropdown(choices=service.active_plates(), label="Parked vehicle (plate)")
                        with gr.Row():
                            preview_btn = gr.Button("Preview fee")
                            exit_btn = gr.Button("Collect fee & close session", variant="primary")
                        gr.Markdown(f"Fee policy: first hour {money(service.policy.first_hour)}, each additional hour "
                                    f"{money(service.policy.extra_hour)}, daily cap {money(service.policy.daily_cap)}.")
                    with gr.Column(scale=1):
                        exit_out = gr.Markdown("The receipt will appear here.")

            # ---- UC3 ----
            with gr.Tab("Live Occupancy"):
                occ_table = gr.Dataframe(headers=OCC_HEADERS, value=occupancy_rows(), interactive=False,
                                         label="Free vs occupied by level")
                slot_grid = gr.HTML(slot_grid_html())
                active_table = gr.Dataframe(headers=ACTIVE_HEADERS, value=active_rows(), interactive=False,
                                            label="Vehicles currently inside")
                refresh_btn = gr.Button("Refresh now")

            # ---- UC4 ----
            with gr.Tab("Reports"):
                revenue = gr.Markdown(revenue_md())
                export_btn = gr.Button("Export CSV report", variant="primary")
                report_file = gr.File(label="Download report", interactive=False)

        live_outputs = [occ_table, slot_grid, active_table, revenue]
        all_outputs = [exit_plate, *live_outputs]

        entry_btn.click(on_entry, [plate_in, type_in], [entry_out, plate_in, *all_outputs])
        plate_in.submit(on_entry, [plate_in, type_in], [entry_out, plate_in, *all_outputs])
        preview_btn.click(on_preview, [exit_plate], [exit_out])
        exit_btn.click(on_exit, [exit_plate], [exit_out, *all_outputs])
        refresh_btn.click(on_refresh, None, all_outputs)
        export_btn.click(on_export, None, [report_file])

        demo.load(on_refresh, None, all_outputs)
        gr.Timer(5).tick(live_views, None, live_outputs)       # live board refreshes every 5 s

    return demo


demo = build_app()

if __name__ == "__main__":
    demo.launch(
        server_name="0.0.0.0",
        server_port=int(os.environ.get("PORT", 7860)),
        allowed_paths=[str(db.BASE_DIR / "exports")],
    )
