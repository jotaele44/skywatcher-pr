import React from "react";
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { BasemapSwitch, SIDE_BUTTONS, SideButtons, TOP_BUTTONS, TopButtons } from "./MapButtons";
import LayerMenu from "./LayerMenu";
import AircraftCard from "./AircraftCard";
import AircraftSidebar from "./AircraftSidebar";
import FiltersPanel from "./FiltersPanel";
import PanelsMenu from "./PanelsMenu";
import { DEFAULT_SETTINGS, PANELS } from "@/live/liveSettings";
import { normalizeAircraft } from "@/live/aircraftModel";
import { NO_FILTERS } from "@/live/filters";
import { createSignal } from "@/live/signal";

describe("map buttons", () => {
  it("exposes every button from the recording with its adsb.lol meaning", () => {
    const onPress = vi.fn();
    const onPanel = vi.fn();
    const on3d = vi.fn();
    const onNorth = vi.fn();
    render(<TopButtons active={{ T: true }} onPress={onPress} panels={{ filters: true }} onPanel={onPanel} filterCount={2} menuOpen={false} onMenu={() => {}} mode3d={false} on3d={on3d} camera={createSignal({ bearing: -30, pitch: 45 })} onNorth={onNorth} />);
    for (const [name, id] of [["Data sources and recorder", "sources"], [/Timeline/, "timeline"], ["Filters: 2 on", "filters"], ["Map layers", "layers"]]) {
      fireEvent.click(screen.getByRole("button", { name }));
      expect(onPanel).toHaveBeenLastCalledWith(id);
    }
    fireEvent.click(screen.getByRole("button", { name: /Switch to 3/ }));
    fireEvent.click(screen.getByRole("button", { name: /turned 330°, tilted 45°/ }));
    expect(on3d).toHaveBeenCalled();
    expect(onNorth).toHaveBeenCalled();
    expect(TOP_BUTTONS.map((b) => b.id)).toEqual(["U", "H", "T"]);
    fireEvent.click(screen.getByRole("button", { name: /only show military/i }));
    expect(onPress).toHaveBeenCalledWith("U");
    expect(screen.getByRole("button", { name: /All \(T\)racks/ })).toHaveAttribute("aria-pressed", "true");
  });

  it("renders the right-hand column L O K M P I R F plus sidebar, fullscreen, settings and zoom", () => {
    const onPress = vi.fn();
    const onZoom = vi.fn();
    render(<SideButtons active={{}} onPress={onPress} sidebarOpen={false} onSidebar={() => {}} fullscreen={false} onFullscreen={() => {}} settingsOpen={false} onSettings={() => {}} onZoom={onZoom} />);
    expect(SIDE_BUTTONS.filter((b) => !b.spacer).map((b) => b.id)).toEqual(["L", "O", "K", "M", "P", "I", "R", "F"]);
    for (const name of [/Expand aircraft sidebar/, /^Fullscreen$/, /^Settings$/, /\(L\)abels/, /\(F\)ollow/]) {
      expect(screen.getByRole("button", { name })).toBeInTheDocument();
    }
    fireEvent.click(screen.getByRole("button", { name: /\(I\)solate/ }));
    expect(onPress).toHaveBeenCalledWith("I");
    fireEvent.click(screen.getByRole("button", { name: "Zoom in" }));
    fireEvent.click(screen.getByRole("button", { name: "Zoom out" }));
    expect(onZoom.mock.calls).toEqual([[1], [-1]]);
  });
});

describe("layer menu", () => {
  it("switches base layers, toggles overlays and gates openAIP on its key", () => {
    const onChange = vi.fn();
    render(<LayerMenu settings={{ ...DEFAULT_SETTINGS }} onChange={onChange} onClose={() => {}} openaipConfigured={false} />);
    expect(screen.getByRole("radio", { name: /ESRI\.com Satellite/ })).toBeChecked();
    fireEvent.click(screen.getByRole("radio", { name: /OpenStreetMap DE/ }));
    expect(onChange).toHaveBeenCalledWith({ baseLayer: "osm_de" });
    fireEvent.click(screen.getByRole("checkbox", { name: /NOAA Infrared Sat/ }));
    expect(onChange).toHaveBeenCalledWith({ overlays: ["noaa_sat"] });
    expect(screen.getByRole("checkbox", { name: /openAIP TMS/ })).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: /Range rings/ }));
    expect(onChange).toHaveBeenLastCalledWith({ features: { ...DEFAULT_SETTINGS.features, rangeRings: false } });
    for (const title of ["DWD RADOLAN", "UK AWACS Orbits", "US ARTCC Boundaries", "RainViewer Radar", "ESRI.com Geography Labels"]) {
      expect(screen.getByText(title)).toBeInTheDocument();
    }
    fireEvent.change(screen.getByRole("textbox", { name: "Custom tile URL template" }), { target: { value: "https://t.example/{z}/{x}/{y}.png" } });
    fireEvent.click(screen.getByRole("button", { name: "Use custom tiles" }));
    expect(onChange).toHaveBeenLastCalledWith({ customTemplate: "https://t.example/{z}/{x}/{y}.png", baseLayer: "custom_tiles" });
  });
});

describe("filters and panels", () => {
  it("edits one filter at a time and says how many aircraft it hides", () => {
    const onChange = vi.fn();
    render(<FiltersPanel filters={NO_FILTERS} onChange={onChange} shown={12} hidden={3} onDrawArea={() => {}} onClose={() => {}} />);
    expect(screen.getByText("12 shown, 3 hidden")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Altitude, minimum"), { target: { value: "5000" } });
    expect(onChange).toHaveBeenLastCalledWith({ ...NO_FILTERS, altMin: "5000" });
    fireEvent.click(screen.getByRole("checkbox", { name: "Helicopter" }));
    expect(onChange).toHaveBeenLastCalledWith({ ...NO_FILTERS, categories: ["helicopter"] });
    fireEvent.change(screen.getByRole("combobox", { name: "Military" }), { target: { value: "hide" } });
    expect(onChange).toHaveBeenLastCalledWith({ ...NO_FILTERS, military: "hide" });
  });

  it("offers a show or hide switch for every overlay", () => {
    const onToggle = vi.fn();
    render(<PanelsMenu panels={DEFAULT_SETTINGS.panels} onToggle={onToggle} onMapOnly={() => {}} onClose={() => {}} />);
    expect(screen.getAllByRole("checkbox")).toHaveLength(PANELS.length);
    fireEvent.click(screen.getByRole("checkbox", { name: "Status strip" }));
    expect(onToggle).toHaveBeenCalledWith("strip");
  });

  it("switches the map background in one click and does not call it live", () => {
    const onChange = vi.fn();
    render(<BasemapSwitch baseLayer="esri_satellite" onChange={onChange} />);
    expect(screen.getByRole("button", { name: "Satellite" })).toHaveAttribute("title", expect.stringContaining("not live imagery"));
    fireEvent.click(screen.getByRole("button", { name: "Dark" }));
    expect(onChange).toHaveBeenCalledWith("ofm_dark");
  });
});

describe("selected aircraft", () => {
  it("describes it in one sentence and says where the data comes from", () => {
    const now = 1_000_000_000_000;
    const ac = normalizeAircraft({
      hex: "a1b2c3", flight: "AAL1512", t: "B738", alt_baro: 36000, gs: 430, track: 92, baro_rate: 0, type: "adsb_icao",
      lat: 18, lon: -66, seen_pos: 40, sources: ["adsbfi", "opensky"], position_conflict: true,
    }, now);
    render(<AircraftCard ac={ac} details={{ route: "SJU - MIA", traceStatus: "92 points" }} units="nautical" nowMs={now} replaySource="recording" onClear={() => {}} onFollow={() => {}} following={false} onIsolate={() => {}} isolating={false} />);
    expect(screen.getByText("Jet or airliner, level at 36,000 ft, heading east at 430 kt.")).toBeInTheDocument();
    for (const text of ["SJU - MIA", "92 points", "adsb.fi, OpenSky", "ADS-B (adsb_icao)", "40 s", "your recording"]) {
      expect(screen.getByText(text)).toBeInTheDocument();
    }
    expect(screen.getByText(/networks disagree/)).toBeInTheDocument();
  });
});

describe("aircraft sidebar", () => {
  it("lists aircraft, selects rows and holds the selected aircraft's card", () => {
    const onSelect = vi.fn();
    const ac = { ...normalizeAircraft({ hex: "a37f12", flight: "AAL1512", t: "B738", alt_baro: 36000, gs: 430, lat: 18.4, lon: -66.1, squawk: "3037" }), distance_nm: 12 };
    render(<AircraftSidebar aircraft={[ac]} selected={new Set(["a37f12"])} units="nautical" onSelect={onSelect} feed={{ status: "available" }} mode="live" card={<p>card</p>} />);
    expect(screen.getByText("Live aircraft in view: 1")).toBeInTheDocument();
    expect(screen.getByText("card")).toBeInTheDocument();
    fireEvent.click(screen.getByText("AAL1512"));
    expect(onSelect).toHaveBeenCalledWith("a37f12", { additive: false });
  });

  it("credits the networks behind the answer with links", () => {
    const raw = { hex: "a1b2c3", lat: 18, lon: -66, sources: ["adsbfi", "opensky"] };
    const source = { feeds: [{ attribution: "adsb.fi", url: "https://adsb.fi" }, { attribution: "The OpenSky Network", url: "https://opensky-network.org" }] };
    const props = { selected: new Set(["a1b2c3"]), units: "nautical", onSelect: () => {} };
    const { rerender } = render(<AircraftSidebar {...props} aircraft={[normalizeAircraft(raw)]} feed={{ status: "available", source }} mode="live" />);
    expect(screen.getByRole("link", { name: "adsb.fi" })).toHaveAttribute("href", "https://adsb.fi");
    rerender(<AircraftSidebar {...props} aircraft={[]} feed={{ status: "available", source }} mode="replay" />);
    expect(screen.queryByRole("link", { name: "adsb.fi" })).toBeNull();
    expect(screen.getByRole("link", { name: /adsb\.lol/ })).toBeInTheDocument();
  });

  it("explains an unavailable feed instead of showing an empty table", () => {
    render(<AircraftSidebar aircraft={[]} selected={new Set()} units="nautical" onSelect={() => {}} feed={{ status: "upstream_unavailable", reason: "timeout" }} mode="live" />);
    expect(screen.getByText("Feed unavailable: timeout")).toBeInTheDocument();
  });
});
