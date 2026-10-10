"""
Script: 09_workforce.py

Modulo iniziale per analisi del personale sanitario.
"""

import pandas as pd


def aggregate_workforce(df, group_cols, staff_col):
    return df.groupby(group_cols, dropna=False)[staff_col].sum(min_count=1).reset_index()


def add_staff_rate(df, staff_col, population_col, output_col, scale=100000):
    df = df.copy()
    denominator = df[population_col].where(df[population_col] > 0)
    df[output_col] = df[staff_col] / denominator * scale
    return df
