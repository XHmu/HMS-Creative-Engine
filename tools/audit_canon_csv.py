"""Audit a 15-column evidence CSV without modifying the original."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import re


def audit(source, candidate, quarantine, *, chapter, location, summary, grade):
    with source.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = next(reader)
        required = {"data_id", chapter, location, summary, grade}
        if len(header) != 15 or len(set(header)) != 15 or not required <= set(header):
            raise ValueError("CSV 必须有 15 个唯一列名且包含指定的证据字段")
        indices = {name: header.index(name) for name in required}
        records = []
        while True:
            first_line = reader.line_num + 1
            row = next(reader, None)
            if row is None:
                break
            records.append((first_line, reader.line_num, row))
    ids = Counter(row[indices["data_id"]].strip() for _, _, row in records
                  if len(row) > indices["data_id"] and row[indices["data_id"]].strip())
    accepted, isolated = [], []
    for start, end, row in records:
        errors = []
        if len(row) != 15:
            errors.append(f"列数为 {len(row)}，必须人工核对字段位置")
        else:
            value = {key: row[index].strip() for key, index in indices.items()}
            if not value["data_id"] or ids[value["data_id"]] != 1:
                errors.append("data_id 缺失或重复")
            if value[grade] not in {"A", "B", "C", "D", "E"}:
                errors.append("证据等级无效")
            if not re.fullmatch(r"(?:截止)?(?:第)?[1-9][0-9]*(?:章)?", value[chapter]):
                errors.append("章节缺失或需人工解析")
            if not value[location] or not value[summary]:
                errors.append("来源或原文摘要缺失")
        if errors:
            isolated.append({"first_line": start, "last_line": end, "columns": len(row),
                             "errors": errors, "original_fields": row})
        else:
            accepted.append(row)
    with candidate.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(header)
        writer.writerows(accepted)
    with quarantine.open("x", encoding="utf-8") as stream:
        json.dump({"input_columns": dict(Counter(len(row) for _,_,row in records)),
                   "accepted": len(accepted), "repaired": 0, "quarantine": isolated},
                  stream, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "candidate", "quarantine"):
        parser.add_argument(name, type=Path)
    for name in ("chapter", "location", "summary", "grade"):
        parser.add_argument("--"+name, required=True, help="原 CSV 中对应列名")
    audit(**vars(parser.parse_args()))
