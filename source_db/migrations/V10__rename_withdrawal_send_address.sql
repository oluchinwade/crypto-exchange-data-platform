-- Breaking change: the column is renamed. Anything selecting send_address breaks.
ALTER TABLE crypto_withdrawals RENAME COLUMN send_address TO destination_address;
