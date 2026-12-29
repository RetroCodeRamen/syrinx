.PHONY: check run clean
check: 1.img 2.img
	/usr/bin/python3 -m unittest -v test_lab.py
run: check
	/usr/bin/python3 lab.py
%.img: guest.S
	as --32 --defsym SIDE=$* -o $*.o $<
	ld -m elf_i386 -Ttext 0x7c00 --oformat binary -o $@ $*.o
	truncate -s 1474560 $@
clean:
	rm -f 1.o 2.o 1.img 2.img
