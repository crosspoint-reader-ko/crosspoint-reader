#pragma once
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <new>
#define IRAM_ATTR
#define DRAM_ATTR
#define HIGH 1
#define LOW 0
#define INPUT 0
#define OUTPUT 1
#define INPUT_PULLUP 2
#define CHANGE 3
unsigned long millis();
unsigned long micros();
void delay(unsigned long);
void delayMicroseconds(unsigned);
void digitalWrite(int, int);
int digitalRead(int);
inline void pinMode(int, int) {}
inline int digitalPinToInterrupt(int p) { return p; }
inline void attachInterrupt(int, void (*)(), int) {}
inline void detachInterrupt(int) {}
struct SerialPort {
  explicit operator bool() const { return false; }
  void printf(const char*, ...) {}
};
inline SerialPort Serial;
