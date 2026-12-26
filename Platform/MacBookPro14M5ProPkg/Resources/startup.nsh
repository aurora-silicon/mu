@echo -off

echo ==================== J714S-STARTUP-NSH BEGIN ====================
map -r
dir FS1:
dir FS1:\EFI\BOOT
FS1:\EFI\BOOT\BOOTAA64.EFI
echo ==================== J714S-STARTUP-NSH END ====================
