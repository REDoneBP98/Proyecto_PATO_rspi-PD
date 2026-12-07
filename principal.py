# COPIA ESTE CÓDIGO ACTUALIZADO EN LA RASPBERRY, QUE HAS HECHO MÁS DE UN SENSOR
import json
import socket
import signal
import sys
import time
from enum import Enum
from urllib import request
import os

from urllib.error import HTTPError
from dotenv import load_dotenv
from grove.display.jhd1802 import JHD1802
from grove.grove_ultrasonic_ranger import GroveUltrasonicRanger
from grove.grove_mini_pir_motion_sensor import GroveMiniPIRMotionSensor
from grove.gpio import GPIO
from grove.grove_servo import GroveServo
from datetime import datetime, timezone
import seeed_dht


lcd = JHD1802() #PuertoI2C
SensorDistancia = GroveUltrasonicRanger(5) #Sensor de distancia al 5
servo = GroveServo(12) #El servo al PWM
SensorMovimiento = GroveMiniPIRMotionSensor(18) #El sensor de movimiento en el PIN 18
SensorHYT = seeed_dht.DHT("11", 16) # Sensor de humedad y temperatura al 16
buzzer = GPIO(22, GPIO.OUT) # El buzzer al 22

class Bandera(Enum):
    VERDE = "Verde"
    AMARILLA = "Amarilla"
    ROJA = "Roja"

#VARIABLES GLOBALES
levantada = None
posicion_actual_servo = 0
Ultima_Medicion = 0
ultima_posicion_servo = 0
TIEMPO_ESPERA = 4

#                   NO TIENEN PORQUE SER LAS DISTANCIAS REALES    
DISTANCIA_BAND_ROJA = 5.0 # La distancia mínima a partir de la cual se considera bandera roja, cm
DISTANCIA_BAND_AMARILLA = 20.0 # Lo mismo pero para otras banderas

POSICION_BAND_VERDE = 5
POSICION_BAND_AMARILLA = 90
POSICION_BAND_ROJA = 170

load_dotenv()

#QUEDA EL APARTADO QUE MANDA COSAS A SUPABASE
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")

URL_FACT_ACTUATOR_EVENT = SUPABASE_URL.rstrip("/") + "/rest/v1/fact_actuator_event"
URL_FACT_READINGS = SUPABASE_URL.rstrip("/") + "/rest/v1/fact_readings"


def save_fact_readings(distancia_mar, temp, hum, pir, flag_id):
    fecha_hora_act = datetime.now().isoformat()#Hora española, por si hace falta

    row = {#El id lo puede poner supabase solita, igual que la fehca y hora
        "distance_cm": distancia_mar,
        "temp_c": temp,
        "humidity_pct": hum,
        "pir_detected": pir,
        "flag_id": flag_id #Las id de cada bandera estan en la función que declara la bandera en base a la distancia
    }

    req = request.Request(
        URL_FACT_READINGS,
        data=json.dumps(row).encode(),
        method="POST",
        headers={
            "apikey": SUPABASE_KEY,
            "Authorization": f"Bearer {SUPABASE_KEY}",
            "Content-Type": "application/json",
            "Prefer": "return=minimal",
        }
    )

    try:
        request.urlopen(req, timeout=10).close()
        print(f"Data saved, row sended", flush=True)
    except HTTPError as e:
        print(f"Error: {e.code}: {e.read().decode()}", flush=True)
    except Exception as e:
            print(f"upload failed: {e}", flush=True)


def save_fact_actuator_event(lcd_text, flag_id, servo_angle, buzzer_id):
    fecha_hora_act = datetime.now().isoformat()#Hora española, por si hace falta

    row = {
        "lcd_text": lcd_text,
        "flag_id": flag_id,
        "servo_angle": servo_angle,
        "buzz_ms": buzzer_id,
        "duration_ms": 1
    }

    req = request.Request(
        URL_FACT_ACTUATOR_EVENT,
        data=json.dumps(row).encode(),
        method="POST",
        headers={
            "apikey": SUPABASE_KEY,
            "Authorization": f"Bearer {SUPABASE_KEY}",
            "Content-Type": "application/json",
            "Prefer": "return=minimal",
        }
    )

    try:
        request.urlopen(req, timeout=10).close()
        print(f"Data saved, row sended", flush=True)
    except HTTPError as e:
            print(f"Error: {e.code}: {e.read().decode()}", flush=True)
    except Exception as e:
        print(f"upload failed: {e}", flush=True)


#=======================================================================
#=======================================================================


def mostrar_bandera(banderota):
    match banderota:
        case Bandera.VERDE:
            print("Verde=============")
        case Bandera.AMARILLA:
            print("Amarillo----------")
        case Bandera.ROJA:
            print("ROJO-##############")

def detener_prog(sig, frame):
    print("Deteniendo medición....!")
    print("....")
    print("....")
    print("....")
    print("MEDICIÓN DETENIDA")
    buzzer.write(0)
    lcd.clear()
    servo.setAngle(0)
    sys.exit(0)
    
signal.signal(signal.SIGINT, detener_prog)

def medir_distancia():#Medimos la distancia al mar
    print("Midiendo la distancia al mar, pulsa (Ctrl + c) para salir")

    #Obtenemos la distancia
    distancia = SensorDistancia.get_distance()

    #Mostramos el resultado con 2 decimales, en cm.
    print(f"Distancia: {distancia:.2f} cm")
    return distancia

def detect_hum_temp():#Sensor de humedad y temperatura
    humedad, temperatura = SensorHYT.read()

    print (f"Humedad: {humedad} % | Temp: {temperatura}")

    return humedad, temperatura


def declarar_bandera(distancia):
    id = 0
    if distancia <= DISTANCIA_BAND_ROJA:#Bandera roja
        Estado_Bandera = Bandera.ROJA
        id = 3
    elif (distancia <= DISTANCIA_BAND_AMARILLA) and (distancia > DISTANCIA_BAND_ROJA): #Bandera amarilla
        Estado_Bandera = Bandera.AMARILLA
        id = 2
    elif (distancia > DISTANCIA_BAND_AMARILLA): #Bandera verde
        Estado_Bandera = Bandera.VERDE
        id = 1
    return Estado_Bandera, id

def mover_servo(pos_band):#Si se levanta una bandera y ya esta en esa posición, no se hace nada. Sino, se mueve hasta la misma
    global levantada
    global posicion_actual_servo
    ruido = 0
    if (pos_band == POSICION_BAND_VERDE) and (levantada != Bandera.VERDE):
        levantada = Bandera.VERDE
        servo.setAngle(POSICION_BAND_VERDE)
        posicion_actual_servo = POSICION_BAND_VERDE
        ruido = funcion_buzzer(0)
    elif (pos_band == POSICION_BAND_AMARILLA) and (levantada != Bandera.AMARILLA):
        levantada = Bandera.AMARILLA
        servo.setAngle(POSICION_BAND_AMARILLA)
        posicion_actual_servo = POSICION_BAND_AMARILLA
        ruido = funcion_buzzer(0)
    elif (pos_band == POSICION_BAND_ROJA) and (levantada != Bandera.ROJA):
        levantada = Bandera.ROJA
        servo.setAngle(POSICION_BAND_ROJA)
        posicion_actual_servo = POSICION_BAND_ROJA
        ruido = funcion_buzzer(1)
    return posicion_actual_servo, ruido

def Mostrar_LCD(bandera, temp, hum):
    lcd.clear()

    lcd.setCursor(0, 0)
    lcd.write(f"FLAG: {bandera.value:8}")

    lcd.setCursor(1, 0)
    lcd.write(f"Temp:{temp}C Hum:{hum}%")

    return f"FLAG: {bandera.value} / Temp: {temp}C Hum:{hum}%"

def Aviso_Mov_LCD(bandera):#Aviso al detectar movimiento en el mar
    lcd.clear()

    lcd.setCursor(0, 0)
    lcd.write(f"AVISO A BANISTAS")

    lcd.setCursor(1, 0)
    lcd.write(f"BANDERA: {bandera.value:7}")

    time.sleep(2)#Dos segundos de márgen para leer el mensaje

    lcd.clear()
    
    lcd.setCursor(0, 0)
    lcd.write(f"PELIGRO ABANDONA")

    lcd.setCursor(1, 0)
    lcd.write(f"LAS AGUAS")

    return f"AVISO A BANISTAS / BANDERA: {bandera} /// PELIGRO ABANDONA / LAS AGUAS"


def mostrar_información(bandera, temp, hum):
    global Detectar_Movimiento
    global posicion_actual_servo
    ruido = 0
    texto = ""
    match bandera:
        case Bandera.VERDE:
            posicion_actual_servo, ruido = mover_servo(POSICION_BAND_VERDE)
            print("Verde-------------")
            texto = Mostrar_LCD(bandera, temp, hum)
        case Bandera.AMARILLA:
            posicion_actual_servo, ruido = mover_servo(POSICION_BAND_AMARILLA)
            print("Amarillo==========")
            texto = Mostrar_LCD(bandera, temp, hum)
        case Bandera.ROJA:
            posicion_actual_servo, ruido = mover_servo(POSICION_BAND_ROJA)
            print("ROJO-##############")

    return posicion_actual_servo, texto, ruido

def funcion_buzzer(n):
    estado = 0
    if n == 1:
        buzzer.write(1)
        estado = 1
    else:
        buzzer.write(0)
        estado = 0
    return estado

#=======================================================================
#=======================================================================

Son_Buzzer = 0
Ultimo_Guardado = 0
while True:    
    try:
        
        ahora = time.time()
        print("=======================================")
        print(f"{ahora}")
        print("=======================================")
        #El buzzer es el único de out que no siempre funciona, incluso el servo se mueve, aunque luego se quede fijo en una posición, luego no tiene porque reiniciarse
        pir_movimiento = 0
        #Esperamos a que la pase el tiempo suficiente para volver a medir la distancia, humedad, temp, y declarar otra bandera
        if(ahora - Ultima_Medicion) >= TIEMPO_ESPERA:
            Ultima_Medicion = ahora #Transofrmamos la última medición en el ahora
            distancia_mar = medir_distancia()# Medimos la distancia al mar
            Bandera_Declarada, id_band = declarar_bandera(distancia_mar)# Declaramos la bandera en base a la dustancia
            hum, temp = detect_hum_temp()# Cogemos la humedad y temperatura

            ultima_posicion_servo, Info_LCD, Son_Buzzer = mostrar_información(Bandera_Declarada, temp, hum)
            print(f"EL SONIDO: {Son_Buzzer}")
        else:
            Son_Buzzer = funcion_buzzer(0)
        # Ahora movemos la información a los outputs
        
        if Bandera_Declarada == Bandera.ROJA:
            pir_movimiento = SensorMovimiento.read()
            if pir_movimiento == 1:
                info_mov_LCD = Aviso_Mov_LCD(Bandera_Declarada)
                Son_Buzzer = funcion_buzzer(1)
                Fecha_detect_mov = datetime.now().strftime("%d-%m-%Y")#Esto guarda el día en el que se ha detectado movimiento
                Hora_detect_mov = datetime.now().strftime("%H:%M:%S")#Esto guarda la hora en la que se detecto movimiento
            else:
                Info_LCD = Mostrar_LCD(Bandera_Declarada, temp, hum)
        else:
            Son_Buzzer = funcion_buzzer(0)

        if(ahora - Ultimo_Guardado) >= 1:
            Ultimo_Guardado = ahora
            save_fact_readings(distancia_mar, temp, hum, pir_movimiento, id_band)
            if (Bandera_Declarada == Bandera.ROJA) and (pir_movimiento == 1):
                save_fact_actuator_event(info_mov_LCD, id_band, ultima_posicion_servo, Son_Buzzer)
            else:
                save_fact_actuator_event(Info_LCD, id_band, ultima_posicion_servo, Son_Buzzer)
        
        time.sleep(1)
        
    except KeyboardInterrupt:
        lcd.clear()
        buzzer.write(0)
        servo.setAngle(0)