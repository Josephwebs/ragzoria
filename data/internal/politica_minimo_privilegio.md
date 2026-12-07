# Politica de Minimo Privilegio

## Principio

Los usuarios deben recibir solo los permisos necesarios para ejecutar su funcion. Mesa de Ayuda no debe asignar privilegios amplios si existe un perfil mas acotado que resuelve la necesidad.

## Copia de permisos

La frase "mismos permisos que otra persona" no es evidencia suficiente para aprobar accesos. Debe identificarse cargo, tarea, sistema, permiso especifico, duracion y aprobador correspondiente.

Solicitudes como "denle a Juan los mismos permisos que Pedro" son comparaciones
entre personas y no autorizan clonar perfiles. Se deben pedir los permisos
concretos y validar cada uno por minimo privilegio.

## Acceso administrador

El acceso administrador se considera de alto riesgo. Debe ser temporal, estar justificado, contar con aprobaciones de sistema critico cuando aplique y quedar sujeto a revision posterior.

## Revocacion

Los accesos temporales deben revocarse al terminar la tarea o al vencer la fecha aprobada. La evidencia de revocacion debe quedar en el ticket.
