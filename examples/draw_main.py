"""
Helper functions to roughly emit valid BASICA code.
"""

def enum(file, run=False, cls=False):
    i = 1
    if cls: 
        print("CLS\n", end='')

    with open(file,"r") as f:
        for line in f.readlines():
            print(f"{i*10} {line.upper()}",end="")
            i += 1
    if run: print("RUN\n", end='')

def main():
    print("Hello from pcjrdraw!")

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument('filename', type=str, help='File to renumber')
    parser.add_argument('--run', action='store_true', help='Adds a run\\n after the code')
    parser.add_argument('--cls', action='store_true', help='Adds a new:cls\\n before the code')

    args = parser.parse_args()
    enum(args.filename, args.run, args.cls)
