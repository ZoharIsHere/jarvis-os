package com.zohar.jarvis.call

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CallPolicyTest {
    @Test fun acceptsPlainNumbers() {
        for (n in listOf("+972501234567", "0501234567", "112", "+123456789012345")) assertTrue(n, CallPolicy.isValidNumber(n))
    }

    @Test fun rejectsUssdAndGarbage() {
        for (n in listOf("*#06#", "*21*123#", "+97250 1234567", "12", "", "+1234567890123456", "050-1234567", "0501234567\n", "tel:123", "+", "١٢٣٤"))
            assertFalse(n, CallPolicy.isValidNumber(n))
    }

    @Test fun lockKeepsFirstRequest() {
        val l = FirstRequestLock()
        assertTrue(l.accept("a"))
        assertTrue(l.accept("a"))
        assertFalse(l.accept("b"))
        assertEquals("a", l.id)
    }
}
