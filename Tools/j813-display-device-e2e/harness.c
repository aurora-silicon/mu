/* SPDX-License-Identifier: MIT */
/*
 * Host harness for AcpiPlatformDxe/AuraJ813DisplayDevice.c. Verifies that any
 * retired split AURA818D SSDT is withheld fail-closed regardless of PCD or ADT
 * state, while unrelated SSDTs pass through untouched.
 *
 * usage: harness <retired-AURA818D.aml>
 */
#include <Uefi.h>
#include <IndustryStandard/Acpi.h>
#include <Library/AppleDTLib.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

BOOLEAN AppleJ813DisplayTableAdmitted(const EFI_ACPI_DESCRIPTION_HEADER *Table,
                                      UINTN Size);

dt_node_t *dt_get(const char *name)
{
    (void)name;
    return NULL;
}

void *dt_prop(dt_node_t *node, const char *key, size_t *lenp)
{
    (void)node;
    (void)key;
    (void)lenp;
    return NULL;
}

static int checks, failures;
static void check(int ok, const char *what)
{
    checks++;
    failures += !ok;
    printf("%s %s\n", ok ? "PASS" : "FAIL", what);
}

void HostDebugPrint(UINTN level, const char *format, ...)
{
    char fixed[512];
    size_t j = 0;
    va_list ap;
    (void)level;
    for (size_t i = 0; format[i] && j + 2 < sizeof(fixed); i++)
    {
        fixed[j++] = format[i];
        if (format[i] == '%' && format[i + 1] == 'a')
            fixed[j++] = 's', i++;
    }
    fixed[j] = 0;
    va_start(ap, format);
    printf("  log: ");
    vprintf(fixed, ap);
    va_end(ap);
}

/* ---- Fixture ADT ---- */
struct prop
{
    const char *node, *name;
    uint32_t value;
    int width;
    int present;
};
static struct prop props[] = {
    {"/chosen", "chip-id", 0x8142, 4, 1},
    {"/chosen", "board-id", 0x24, 4, 1},
    {"/arm-io/dcp", "compatible", 0x00706364, 4, 1},   /* "dcp" */
    {"/arm-io/disp0", "compatible", 0x70736964, 4, 1}, /* "disp" */
};
#define NPROPS (sizeof(props) / sizeof(props[0]))
static uint8_t scratch[NPROPS][4];

void *dt_get_prop(const char *device, const char *prop, size_t *size)
{
    for (size_t i = 0; i < NPROPS; i++)
        if (props[i].present && !strcmp(device, props[i].node) && !strcmp(prop, props[i].name))
        {
            memcpy(scratch[i], &props[i].value, 4);
            *size = (size_t)props[i].width;
            return scratch[i];
        }
    return NULL;
}

static uint8_t *aml;
static size_t aml_size;
static int try_table(uint8_t *copy, size_t size)
{
    memcpy(copy, aml, aml_size);
    return AppleJ813DisplayTableAdmitted((EFI_ACPI_DESCRIPTION_HEADER *)copy, size);
}

int main(int argc, char **argv)
{
    FILE *f;
    uint8_t *copy;
    if (argc != 2 || !(f = fopen(argv[1], "rb")))
        return 2;
    fseek(f, 0, SEEK_END);
    aml_size = (size_t)ftell(f);
    rewind(f);
    aml = malloc(aml_size);
    copy = malloc(aml_size);
    if (aml == NULL || copy == NULL || fread(aml, 1, aml_size, f) != aml_size)
    {
        fclose(f);
        free(copy);
        free(aml);
        return 2;
    }
    fclose(f);

    check(try_table(copy, aml_size) == 0 && memcmp(copy, aml, aml_size) == 0,
          "retired AURA818D withheld fail-closed and untouched");
    check(try_table(copy, aml_size - 1) == 0,
          "truncated AURA818D withheld fail-closed");
    {
        /* Any other table passes through untouched. */
        EFI_ACPI_DESCRIPTION_HEADER other = {0};
        memcpy(&other.Signature, "SSDT", 4);
        memcpy(&other.OemTableId, "AURA817F", 8);
        other.Length = sizeof(other);
        check(AppleJ813DisplayTableAdmitted(&other, sizeof(other)) == 1,
              "non-AURA818D tables pass through");
    }

    printf("RESULT %s %d\n", failures ? "FAIL" : "PASS", checks);
    free(copy);
    free(aml);
    return failures != 0;
}
