.PHONY: check unit ui smoke verify
check: unit ui
unit:
	/usr/bin/python3 -B -m unittest discover -v -s . -p 'test_*.py'
	$(MAKE) -C lab check
ui:
	node prototype/test-ui.cjs
smoke:
	/usr/bin/python3 -B tools/syrinx-vm-check.py
verify: check
	$(MAKE) smoke
