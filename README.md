# CSV-to-GetResponse-import

This project provides a tool to process CSV files and prepare them for import into GetResponse, a popular email marketing platform.

## Requirements

- Python 3.13 or higher
- [uv](https://github.com/astral-sh/uv) for dependency management

## Installation

1. Clone the repository:
    ```sh
    git clone https://github.com/bzelaznicki/CSV-to-GetResponse-import.git
    ```
2. Navigate to the project directory:
    ```sh
    cd CSV-to-GetResponse-import
    ```
3. Create the virtual environment and install dependencies with uv:
    ```sh
    uv sync
    ```

## Usage

To run the program, use the following command:
```sh
uv run main.py <path_to_csv_file>
```

Replace `<path_to_csv_file>` with the path to your CSV file.

### Example

```sh
uv run main.py /path/to/your/file.csv
```

This will process the CSV file and prepare it for import to GetResponse. The output will be saved in a format compatible with GetResponse's import requirements.

### Repairing lost characters

Some exports arrive with letters already replaced by `�` (e.g. `Ma�gorzata`), usually because the file was decoded with the wrong encoding before export. The original letters can't be decoded back, but they can be reconstructed with `--fix-encoding`:

```sh
uv run main.py --fix-encoding /path/to/your/file.csv
```

Each damaged word is fixed in one of two ways:

- **dictionary**: the same word appears correctly spelled elsewhere in the file (`Ma�gorzata` → `Małgorzata`). These fixes are reliable.
- **guess**: the word appears nowhere else, so the letter that best fits its neighbours is chosen. Some guesses will be wrong.

Every repair is written to `<file>_encoding_fixes.csv` with its line number and method. Review the `guess` rows before importing. Without the flag, the converter prints a warning when it finds `�` characters.

To only repair the file without converting it, run `uv run fix_encoding.py <file>`. This writes `<file>_fixed.csv` and `<file>_fixed_changes.csv`.

### Features

- Validates the structure of the input CSV file.
- Handles exports with a trailing delimiter on every row and exports that don't quote fields.
- Optionally reconstructs characters lost as `�` (`--fix-encoding`).
- Cleans and formats data to meet GetResponse's import specifications.
- Outputs a new CSV file ready for upload.

## Testing

To run the tests for this project, use the following command:
```sh
uv run test.py
```

This will execute the test suite to ensure the program is functioning as expected.

## Contributing

Contributions are welcome! If you have suggestions for improvements or new features, feel free to open an issue or submit a pull request.

## License

This project is licensed under the MIT License. See the LICENSE file for details.
