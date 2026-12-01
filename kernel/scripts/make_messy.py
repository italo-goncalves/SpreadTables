"""Make samples/penguins_messy.csv: the Palmer penguins with the problems real data has.

Run from the repository root:  kernel/.venv/bin/python kernel/scripts/make_messy.py
Fixed seed, so the file is the same every time. What it changes:
- species and island in other spellings: case, extra spaces, accents, a typo or two;
- sex written several ways (male, Male, M, MALE) and "." for unknown;
- bill length with a decimal comma in some rows, so the column reads as text;
- exact and near-duplicate rows (the same bird again, typed differently).
"""

import os

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main() -> None:
    rng = np.random.default_rng(20261201)
    df = pd.read_csv(os.path.join(ROOT, "samples", "penguins.csv"))
    n = len(df)

    def some(share: float) -> np.ndarray:
        return rng.random(n) < share

    species_variants = {"Adelie": ["adelie", "Adelie ", " Adélie", "ADELIE", "Adeline"],
                        "Gentoo": ["gentoo", "Gentoo  ", "Gentto"],
                        "Chinstrap": ["chinstrap", "Chin strap", "Chinstrap "]}
    island_variants = {"Biscoe": ["biscoe", "Bisco", "Biscoe "], "Dream": ["dream", " Dream"],
                       "Torgersen": ["Torgerson", "torgersen"]}
    df["species"] = [rng.choice(species_variants[v]) if m else v for v, m in zip(df["species"], some(0.12))]
    df["island"] = [rng.choice(island_variants[v]) if m else v for v, m in zip(df["island"], some(0.10))]
    sex_variants = {"male": ["Male", "M", "MALE"], "female": ["Female", "F", "FEMALE"]}
    df["sex"] = [rng.choice(sex_variants[v]) if isinstance(v, str) and m else v
                 for v, m in zip(df["sex"], some(0.15))]
    df.loc[df["sex"].isna() & some(0.6), "sex"] = "."
    bill = df["bill_length_mm"].astype("object")
    comma = some(0.08) & df["bill_length_mm"].notna().to_numpy()
    bill[comma] = [f"{v:.1f}".replace(".", ",") for v in df.loc[comma, "bill_length_mm"]]
    df["bill_length_mm"] = bill
    exact = df.sample(6, random_state=1)
    near = df.sample(6, random_state=2).copy()
    near["species"] = near["species"].astype(str).str.upper() + "  "
    near["island"] = " " + near["island"].astype(str).str.lower()
    out = pd.concat([df, exact, near]).sample(frac=1, random_state=3).reset_index(drop=True)
    path = os.path.join(ROOT, "samples", "penguins_messy.csv")
    out.to_csv(path, index=False)
    print("wrote", path, len(out), "rows")


if __name__ == "__main__":
    main()
