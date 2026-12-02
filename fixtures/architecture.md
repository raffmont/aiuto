# Synthetic Computer Architecture teaching notes

RISC-V is a load-store architecture. Arithmetic instructions operate on registers, while explicit load and store instructions move data between registers and memory.
The RISC-V register x0 always reads as zero. Attempts to write it are ignored.
The effective address of a RISC-V load or store is the sum of the base register and a sign-extended immediate offset.
A load reads memory at the effective address and writes a register. A store writes a register's value to memory at the effective address.
Temporal locality means the same data is likely to be used again soon. Spatial locality means nearby addresses are likely to be used soon.
A cache hit can be served by the cache. A cache miss requires access to a lower level of the memory hierarchy, typically increasing latency.
A cache line holds a contiguous block of bytes, so fetching one line may also bring in nearby data.

RISC-V è un'architettura load-store. Le istruzioni aritmetiche operano sui registri, mentre le istruzioni esplicite di caricamento e memorizzazione trasferiscono dati tra registri e memoria.
Il registro x0 in RISC-V si legge sempre come zero. I tentativi di scrittura vengono ignorati.
L'indirizzo effettivo di una load o store RISC-V è la somma del registro base e di un offset immediato esteso con segno.
Una load legge la memoria all'indirizzo effettivo e scrive un registro. Una store scrive in memoria il valore di un registro all'indirizzo effettivo.
Per località temporale si intende il probabile riutilizzo a breve dello stesso dato. Per località spaziale si intende il probabile accesso a breve a indirizzi vicini.
Un hit viene servito dalla cache. Un miss richiede un accesso a un livello inferiore della gerarchia di memoria e tipicamente aumenta la latenza.
Una linea di cache contiene un blocco contiguo di byte, quindi un singolo caricamento può portare in cache anche i dati vicini.
