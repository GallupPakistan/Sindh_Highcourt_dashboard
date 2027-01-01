# Sindh High Court cause list: naya setup

```
scraper/sindh_parser.py    PDF parser
scraper/update_sindh.py    roz ka download + parse + save
data/sindh/cases/          asal hearings, har mahine ki alag Parquet file
data/sindh/discharged/     "stand discharged/adjourned" cases (sirf case number)
data/sindh/adjournments/   wakeelon ki general adjournment
data/sindh/update_log.csv  kis din, kis shehar ki kitni rows aayin
dashboard/app.py           Streamlit dashboard
.github/workflows/         roz ka automatic update
```

## Chalana

```
pip install -r scraper/requirements.txt -r dashboard/requirements.txt
python scraper/update_sindh.py                                    # pichle aur aglay 3 din
python scraper/update_sindh.py --from 2026-12-15 --to 2026-12-15  # koi khaas date
python scraper/update_sindh.py --pdf-folder "D:/pdfs"             # maujood PDFs se dobara banana
python scraper/update_sindh.py --excel 2026-12                    # ek mahine ki Excel
streamlit run dashboard/app.py
```

## Yaad rakhein

- `Judges` mein bench ke tamam judges " & " se jure hote hain. Dashboard ke judge charts har judge ko
  alag ginte hain, is liye un ka jor total hearings se zyada hota hai.
- `Is_Clubbed = True` wale cases PDF mein kisi doosre case ke sath lage hue hain; `Sr_No` us case ka hai.
- Chief Justice ka naam PDF mein nahi hota, sirf "CHIEF JUSTICE" likha hota hai.
- Har (shehar, date) poori replace hoti hai, is liye script dobara chalane se duplicate nahi bante.
- PDFs repo mein commit nahi hotin. GitHub Actions unhein 90 din tak artifact ke tor par rakhta hai.
