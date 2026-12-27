import sys

with open(sys.argv[1],'r') as f:
    i = 10
    for line in f.readlines():
        print(f"{i} {line}",end='')
        i += 10
