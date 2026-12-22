"""Fictional squads. Every surname is unique across all squads so a name in a
question maps to exactly one player."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Squad:
    key: str
    name: str
    short: str
    # Batting order. Index 5 keeps wicket; indexes 6-10 are the five bowlers.
    players: tuple[str, ...]

    @property
    def bowlers(self) -> tuple[str, ...]:
        return self.players[6:11]

    @property
    def keeper(self) -> str:
        return self.players[5]


SQUADS: dict[str, Squad] = {
    "bolts": Squad(
        "bolts", "Bengal Bolts", "BEN",
        ("R. Malhotra", "A. Sen", "K. Iyer", "V. Bose", "S. Qureshi", "P. Dutta",
         "M. Ghosh", "N. Chatterjee", "J. Mondal", "D. Roy", "H. Pal"),
    ),
    "monsoons": Squad(
        "monsoons", "Malabar Monsoons", "MAL",
        ("A. Nair", "J. Thomas", "S. Menon", "F. Kurian", "L. Varghese", "R. Pillai",
         "T. Fernando", "B. Joseph", "C. Mathew", "G. Panicker", "Y. Kutty"),
    ),
    "tigers": Squad(
        "tigers", "Thar Tigers", "THR",
        ("K. Rathore", "M. Shekhawat", "A. Bhati", "D. Chauhan", "P. Solanki", "V. Rawat",
         "S. Jhala", "H. Parmar", "N. Gehlot", "L. Bishnoi", "U. Charan"),
    ),
    "kites": Squad(
        "kites", "Konkan Kites", "KON",
        ("O. Sawant", "E. Desai", "I. Gawde", "Z. Naik", "W. Parab", "Q. Kamat",
         "X. Shetty", "R. Prabhu", "T. Gaonkar", "M. Rane", "P. Salgaonkar"),
    ),
}

DEMO_TEAMS = ("bolts", "monsoons")
