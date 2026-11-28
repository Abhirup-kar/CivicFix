import L from "leaflet";
import { useEffect } from "react";
import { Marker, useMapEvents } from "react-leaflet";
import type { IssueCategory } from "../types";

const CATEGORY_COLORS: Record<IssueCategory, string> = {
  pothole: "#b42318",
  garbage: "#b54708",
  streetlight: "#6941c6",
  waterlogging: "#026aa2",
  footpath: "#0d7c75",
  other: "#475467",
};

export function createCategoryIcon(category: IssueCategory): L.DivIcon {
  const color = CATEGORY_COLORS[category] || "#0d7c75";
  const html = `
    <div style="
      width: 26px; height: 26px; border-radius: 50% 50% 50% 0;
      background: ${color}; transform: rotate(-45deg);
      border: 2px solid #fff; box-shadow: 0 2px 6px rgba(0,0,0,0.35);
      display: flex; align-items: center; justify-content: center;
    ">
      <div style="width: 8px; height: 8px; border-radius: 50%; background: #fff; transform: rotate(45deg);"></div>
    </div>`;
  return L.divIcon({
    className: "civicfix-pin-icon",
    html,
    iconSize: [26, 26],
    iconAnchor: [13, 26],
    popupAnchor: [0, -24],
  });
}

export function createClusterIcon(count: number): L.DivIcon {
  return L.divIcon({
    className: "civicfix-cluster-icon",
    html: `<div style="
      width: 34px; height: 34px; border-radius: 50%;
      background: #0f2942; color: #fff; font-weight: 700; font-size: 13px;
      border: 2px solid #edf7f5; box-shadow: 0 2px 8px rgba(0,0,0,0.35);
      display: flex; align-items: center; justify-content: center;
    ">${count}</div>`,
    iconSize: [34, 34],
    iconAnchor: [17, 17],
  });
}

export function createPickerIcon(): L.DivIcon {
  return L.divIcon({
    className: "civicfix-picker-icon",
    html: `<div style="
      width: 22px; height: 22px; border-radius: 50%;
      background: #0d7c75; border: 3px solid #ffffff;
      box-shadow: 0 0 0 2px #0f2942, 0 3px 8px rgba(0,0,0,0.4);
    "></div>`,
    iconSize: [22, 22],
    iconAnchor: [11, 11],
  });
}

export function MapZoomTracker({ onZoomChange }: { onZoomChange: (zoom: number) => void }) {
  const map = useMapEvents({
    zoomend: () => onZoomChange(map.getZoom()),
  });
  useEffect(() => {
    onZoomChange(map.getZoom());
  }, [map, onZoomChange]);
  return null;
}

export function ClickablePinPicker({
  lat,
  lon,
  onSelect,
}: {
  lat: number;
  lon: number;
  onSelect: (newLat: number, newLon: number) => void;
}) {
  useMapEvents({
    click(e) {
      onSelect(Number(e.latlng.lat.toFixed(6)), Number(e.latlng.lng.toFixed(6)));
    },
  });

  return (
    <Marker
      position={[lat, lon]}
      icon={createPickerIcon()}
      draggable
      eventHandlers={{
        dragend: (e) => {
          const pos = (e.target as L.Marker).getLatLng();
          onSelect(Number(pos.lat.toFixed(6)), Number(pos.lng.toFixed(6)));
        },
      }}
    />
  );
}
