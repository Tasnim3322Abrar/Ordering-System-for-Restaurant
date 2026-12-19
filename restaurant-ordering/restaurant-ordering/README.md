# Restaurant QR Ordering System

Customers scan the QR code on their table, order from the menu, and follow their order live.
Staff see orders per table, set a preparation time, mark ready/served. Everything is recorded.

## Run it (PyCharm)
1. File > Open > select this folder.
2. File > Settings > Project > Python Interpreter > Add Interpreter > Add Local Interpreter > Virtualenv Environment (New).
3. Open the Terminal tab in PyCharm and run: `pip install -r requirements.txt`
4. Right-click `app.py` > Run 'app'.
5. Customer test link: run `python make_qr.py http://127.0.0.1:5000`, then open `qr_codes/table_1.png`
   (or copy the URL it prints). Staff: http://127.0.0.1:5000/staff (password `staff123`).

## Settings (environment variables)
RESTAURANT_NAME, CURRENCY, TABLE_COUNT, STAFF_PASSWORD, SECRET_KEY.
In PyCharm: Run > Edit Configurations > Environment variables, e.g.
`RESTAURANT_NAME=Spice Garden;CURRENCY=৳;TABLE_COUNT=12;STAFF_PASSWORD=mystrongpass;SECRET_KEY=long-random-text`
IMPORTANT: if you change SECRET_KEY or TABLE_COUNT, print the QR codes again.

## Push to GitHub
git init
git add .
git commit -m "Restaurant ordering system"
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/YOUR-REPO.git
git push -u origin main

## Put it online (so phones can reach it)
Use a host such as PythonAnywhere, Render or Railway. Start command: `gunicorn app:app`.
Set the environment variables above, then run `python make_qr.py https://your-domain.com`
and print qr_codes/table_N.png for each table. Use HTTPS.
Note: keep the restaurant.db file on persistent storage, it holds your records.
