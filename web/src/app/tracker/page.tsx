import type { Metadata } from "next";
import BetTrackerPage from "@/components/BetTrackerPage";

export const metadata: Metadata = {
  title: "Bet Tracker — Backyard Sports",
  description:
    "Track daily, weekly, monthly, and yearly units and dollars won with an interactive calendar and auto-graded bet history.",
};

export default function TrackerRoutePage() {
  return <BetTrackerPage />;
}
