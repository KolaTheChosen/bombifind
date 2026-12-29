"""Create a small read-only-friendly SQLite demo database for Bombifind."""

import os
import sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(HERE, "bombifind_demo.db")


def build(path: str = DB_PATH) -> str:
    if os.path.exists(path):
        os.remove(path)

    conn = sqlite3.connect(path)
    cur = conn.cursor()
    cur.executescript(
        """
        PRAGMA foreign_keys = ON;

        CREATE TABLE customers (
            customer_id INTEGER PRIMARY KEY,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL,
            phone TEXT NOT NULL,
            national_id TEXT NOT NULL,
            city TEXT NOT NULL,
            signup_date TEXT NOT NULL
        );

        CREATE TABLE products (
            product_id INTEGER PRIMARY KEY,
            product_name TEXT NOT NULL,
            category TEXT NOT NULL,
            unit_price REAL NOT NULL
        );

        CREATE TABLE employees (
            employee_id INTEGER PRIMARY KEY,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL,
            department TEXT NOT NULL,
            salary REAL NOT NULL,
            hire_date TEXT NOT NULL
        );

        CREATE TABLE orders (
            order_id INTEGER PRIMARY KEY,
            customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
            product_id INTEGER NOT NULL REFERENCES products(product_id),
            employee_id INTEGER NOT NULL REFERENCES employees(employee_id),
            quantity INTEGER NOT NULL,
            total_amount REAL NOT NULL,
            order_date TEXT NOT NULL,
            status TEXT NOT NULL
        );
        """
    )

    customers = [
        (1, "Ada Nowak", "ada.nowak@example.com", "+48 600 100 201", "PL-820104-12345", "Warsaw", "2024-01-12"),
        (2, "Jan Kowalski", "jan.kowalski@example.com", "+48 600 100 202", "PL-790512-23456", "Krakow", "2024-02-03"),
        (3, "Maja Wisniewska", "maja.wisniewska@example.com", "+48 600 100 203", "PL-881122-34567", "Gdansk", "2024-03-19"),
        (4, "Piotr Zielinski", "piotr.zielinski@example.com", "+48 600 100 204", "PL-850730-45678", "Wroclaw", "2024-04-08"),
        (5, "Ewa Kaminska", "ewa.kaminska@example.com", "+48 600 100 205", "PL-910215-56789", "Poznan", "2024-05-27"),
        (6, "Tomasz Lewandowski", "tomasz.lewandowski@example.com", "+48 600 100 206", "PL-830609-67890", "Lodz", "2024-06-14"),
        (7, "Anna Wojcik", "anna.wojcik@example.com", "+48 600 100 207", "PL-870411-78901", "Szczecin", "2024-07-02"),
        (8, "Michal Kaczmarek", "michal.kaczmarek@example.com", "+48 600 100 208", "PL-800928-89012", "Bydgoszcz", "2024-08-21"),
        (9, "Zofia Mazur", "zofia.mazur@example.com", "+48 600 100 209", "PL-920317-90123", "Lublin", "2024-09-09"),
        (10, "Kamil Grabowski", "kamil.grabowski@example.com", "+48 600 100 210", "PL-860105-11223", "Bialystok", "2024-10-30"),
    ]
    cur.executemany("INSERT INTO customers VALUES (?, ?, ?, ?, ?, ?, ?)", customers)

    products = [
        (1, "Pierogi Ruskie (frozen 1kg)", "Food", 12.50),
        (2, "Espresso Beans 1kg", "Beverages", 34.00),
        (3, "Ceramic Mug", "Home", 18.90),
        (4, "Wool Scarf", "Apparel", 45.00),
        (5, "Notebook A5", "Stationery", 9.99),
        (6, "Honey Jar 500g", "Food", 15.40),
        (7, "Desk Lamp", "Home", 79.00),
        (8, "Green Tea 100g", "Beverages", 11.20),
    ]
    cur.executemany("INSERT INTO products VALUES (?, ?, ?, ?)", products)

    employees = [
        (1, "Bartek Nowicki", "bartek.nowicki@company.example", "Sales", 6100.0, "2022-03-01"),
        (2, "Karolina Dabrowska", "karolina.dabrowska@company.example", "Sales", 6400.0, "2022-07-15"),
        (3, "Lukasz Szymanski", "lukasz.szymanski@company.example", "Ops", 5800.0, "2023-01-10"),
        (4, "Monika Pawlak", "monika.pawlak@company.example", "Support", 5200.0, "2023-05-22"),
    ]
    cur.executemany("INSERT INTO employees VALUES (?, ?, ?, ?, ?, ?)", employees)

    orders = []
    statuses = ["completed", "completed", "shipped", "pending", "cancelled"]
    for i in range(1, 121):
        customer_id = (i % 10) + 1
        product_id = (i % 8) + 1
        employee_id = (i % 4) + 1
        quantity = (i % 5) + 1
        unit_price = products[product_id - 1][3]
        total_amount = round(unit_price * quantity, 2)
        month = (i % 12) + 1
        day = (i % 27) + 1
        orders.append(
            (
                i,
                customer_id,
                product_id,
                employee_id,
                quantity,
                total_amount,
                f"2025-{month:02d}-{day:02d}",
                statuses[i % len(statuses)],
            )
        )
    cur.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?, ?)", orders)

    conn.commit()
    conn.close()
    return path


if __name__ == "__main__":
    print(build())
