from constants import *
from converter import *
from fix_encoding import REPLACEMENT, fix_mojibake, repair_all, write_change_log, summarize
import argparse
import sys
import os

def parse_arguments():
    parser = argparse.ArgumentParser(description='Convert CSV file with tags to expanded format')
    parser.add_argument('input_file', help='Path to the input CSV file')
    parser.add_argument('--fix-encoding', action='store_true',
                        help="Repair garbled (£ódŸ instead of Łódź) or lost ('�') Polish letters and log every repair to <input>_encoding_fixes.csv")
    return parser.parse_args()

def main():
    args = parse_arguments()
    try:
        # Read the input CSV
        input_data = read_csv(args.input_file)

        # Some exports arrive with Polish letters garbled (Windows-1250 misread,
        # e.g. "£ódŸ") or already replaced by '�'. With --fix-encoding,
        # repair them and log every change for review.
        if args.fix_encoding:
            input_data, changes = repair_all(input_data)
            if changes:
                print(summarize(changes, input_data))
                base, _ = os.path.splitext(args.input_file)
                log_path = f'{base}_encoding_fixes.csv'
                write_change_log(changes, log_path)
                print(f"Review the repairs in: {log_path}")
        else:
            garbled = len(fix_mojibake(input_data)[1])
            if garbled:
                print(f"Warning: {garbled} words look garbled by a wrong encoding (e.g. £ódŸ or ≈Å√≥d≈∫ instead of Łódź). "
                      "Re-run with --fix-encoding to decode them.")
            if REPLACEMENT in input_data:
                print(f"Warning: {input_data.count(REPLACEMENT)} characters were lost ('�') before export. "
                      "Re-run with --fix-encoding to reconstruct them.")

        # Convert the data
        headers, rows = convert_csv(input_data)
        
        # Write the converted data
        output_filepath = write_csv(headers, rows, args.input_file)
        print(f"Converted file saved to: {output_filepath}")
        
    except FileNotFoundError:
        print(f"Error: Could not find file '{args.input_file}'")
        sys.exit(1)
    except Exception as e:
        print(f"Error: {str(e)}")
        sys.exit(1)

if __name__ == '__main__':
    main()