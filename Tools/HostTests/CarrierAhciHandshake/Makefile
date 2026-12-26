# Host test of the D1 AHCI handshake parser and board table
# (AppleSiliconPkg CarrierAhciHandshake.h), the code CarrierAhciDxe runs on
# /chosen/aura,windows-ahci-v1.
# No inputs, no private data.
# usage: make && ./ahci_handshake_test

MU ?= ../../..
SHARED := $(MU)/Silicon/Apple/AppleSiliconPkg/Include
CFLAGS := -std=gnu11 -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined -Ishim -I$(SHARED)
ahci_handshake_test: ahci_handshake_test.c $(SHARED)/CarrierAhciHandshake.h
	cc $(CFLAGS) -o $@ ahci_handshake_test.c
clean:
	rm -f ahci_handshake_test
