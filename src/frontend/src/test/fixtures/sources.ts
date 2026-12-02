import type { Source } from "@/lib/context";

/** A small registry: Geneva chambers first, as Django sends them. */
export const SOURCES: Source[] = [
  {
    value: "chambre_administrative",
    label: "Chambre Administrative",
    level: "cantonal",
    canton: "GE",
    available: true,
  },
  {
    value: "chambre_penale",
    label: "Chambre Penale",
    level: "cantonal",
    canton: "GE",
    available: true,
  },
  {
    value: "bundesgericht",
    label: "Tribunal fédéral (Bundesgericht)",
    level: "federal",
    canton: "CH",
    available: true,
  },
  {
    value: "atf",
    label: "Tribunal fédéral — arrêts principaux (ATF)",
    level: "federal",
    canton: "CH",
    available: true,
  },
  {
    value: "zh_og",
    label: "Zurich — Tribunal supérieur (Obergericht)",
    level: "cantonal",
    canton: "ZH",
    available: true,
  },
  {
    value: "zh_vg",
    label: "Zurich — Tribunal administratif (Verwaltungsgericht)",
    level: "cantonal",
    canton: "ZH",
    available: true,
  },
  {
    value: "vd_tc",
    label: "Vaud — Tribunal cantonal",
    level: "cantonal",
    canton: "VD",
    available: true,
  },
  {
    value: "ge_tp",
    label: "Genève — Tribunal pénal",
    level: "cantonal",
    canton: "GE",
    available: true,
  },
  {
    value: "echr",
    label: "Cour européenne des droits de l'homme (CEDH)",
    level: "international",
    canton: "",
    available: true,
  },
];
